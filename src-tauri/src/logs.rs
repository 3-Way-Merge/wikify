//! sidecar 출력 기록 (docs/SPEC.md §1 문제 해결 로그).
//!
//! sidecar의 stdout·stderr를 파이프로 받아 줄 단위로 시크릿을 가린 뒤에만 `sidecar.log`에 쓴다.
//! 디스크의 원본 파일이 곧 안전한 사본이라 로그 폴더를 열어도, 화면에서 복사해도 같은 내용이다.
//! 기동마다 직전 로그의 끝부분을 다시 가려 `sidecar.prev.log`로 남긴다(1세대).

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::path::Path;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

pub const CURRENT: &str = "sidecar.log";
pub const PREVIOUS: &str = "sidecar.prev.log";
const TAIL_BYTES: u64 = 256 * 1024;
const TAIL_LINES: usize = 500;
// 줄바꿈 없이 쏟아지는 출력도 셸 메모리를 끝없이 쓰지 않게 한 줄을 이 길이에서 자른다.
const LINE_BYTES: usize = 16 * 1024;
const REDACTED: &str = "[REDACTED]";
// 값 앞부분만 보고 아는 키: LLM 키(GMS·OpenAI·Anthropic·Gemini)와 Notion 토큰.
const KEY_PREFIXES: [&str; 5] = ["S16", "sk-", "AIza", "ntn_", "secret_"];
// 접두사 뒤가 이보다 짧으면 키가 아니라 낱말로 본다(sk-learn 등).
const KEY_MIN_REST: usize = 8;
// 이름 뒤의 값을 가리는 헤더. `-`와 `_`를 같게 보아 HTTP_X_WIKIFY_LOCAL_TOKEN, WIKIFY_LOCAL_TOKEN도 잡는다.
const TOKEN_NAME: &[u8] = b"wikify-local-token";

#[derive(Clone)]
pub struct SidecarLog(Arc<Mutex<File>>);

impl SidecarLog {
    /// 직전 `sidecar.log`의 끝부분을 가려 `sidecar.prev.log`로 옮기고 빈 `sidecar.log`를 연다.
    /// 직전 로그를 옮기지 못해도 기동은 막지 않는다.
    pub fn open(dir: &Path) -> io::Result<Self> {
        let current = dir.join(CURRENT);
        if let Some(text) = tail(&current) {
            let _ = fs::write(dir.join(PREVIOUS), text);
        }
        // 기동이 겹치면 앞 실행의 스레드가 옛 핸들로 계속 쓴다. 덧붙이기 모드여야 그 줄이
        // 비운 파일의 옛 위치(앞을 NUL로 채운 구멍) 대신 끝에 붙는다. Rust는 비우기와 덧붙이기를 함께 열지 못한다.
        File::create(&current)?;
        let file = OpenOptions::new().append(true).open(current)?;
        Ok(Self(Arc::new(Mutex::new(file))))
    }

    /// stdout·stderr를 이 로그로 받는 프로세스를 띄운다. 반환한 스레드는 두 파이프가 닫히면 끝난다.
    /// 두 스트림을 한 파이프(2>&1)로 합치면 한쪽이 나눠 쓴 키 사이에 다른 쪽 줄바꿈이 끼어 키 조각이
    /// 가림을 빠져나간다. 그래서 스트림마다 줄을 따로 모으고, 두 스트림 사이의 줄 순서는 근사치다.
    pub fn spawn(&self, cmd: &mut Command) -> io::Result<(Child, [JoinHandle<()>; 2])> {
        let mut child = cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()?;
        let (out, err) = (child.stdout.take(), child.stderr.take());
        let (a, b) = (self.clone(), self.clone());
        let pumps = [
            thread::spawn(move || out.map_or((), |p| a.pump(p))),
            thread::spawn(move || err.map_or((), |p| b.pump(p))),
        ];
        Ok((child, pumps))
    }

    /// 끝날 때까지 기다리고, 남은 출력을 기록한 뒤 종료 상태를 돌려준다. 파이프를 물려받은 손자
    /// 프로세스가 있으면 파이프가 닫히지 않으므로 출력 기록은 1초까지만 기다린다(기동을 막지 않는다).
    pub fn run(&self, cmd: &mut Command) -> io::Result<ExitStatus> {
        let (mut child, pumps) = self.spawn(cmd)?;
        let status = child.wait();
        let deadline = Instant::now() + Duration::from_secs(1);
        while pumps.iter().any(|p| !p.is_finished()) && Instant::now() < deadline {
            thread::sleep(Duration::from_millis(10));
        }
        status
    }

    /// 셸이 본 기동 실패 원인을 sidecar 출력과 같은 파일에 남긴다.
    pub fn note(&self, message: &str) {
        self.write(format!("[wikify] {message}").as_bytes(), false);
    }

    // 파이프를 EOF까지 읽는다. 파일 쓰기가 실패해도 계속 비워야 sidecar가 가득 찬 파이프에 막히지 않는다.
    fn pump(&self, pipe: impl Read) {
        let mut reader = BufReader::new(pipe);
        let (mut line, mut cut) = (Vec::new(), false);
        loop {
            let (used, done) = match reader.fill_buf() {
                Ok([]) => break,
                Ok(buf) => {
                    let end = buf.iter().position(|&b| b == b'\n');
                    let mut body = &buf[..end.unwrap_or(buf.len())];
                    if end.is_some() {
                        // Windows 파이썬의 CRLF도 줄 끝으로 보아 상한에 넣지 않는다.
                        body = body.strip_suffix(b"\r").unwrap_or(body);
                    }
                    let room = LINE_BYTES.saturating_sub(line.len());
                    cut |= body.len() > room;
                    line.extend_from_slice(&body[..body.len().min(room)]);
                    (end.map_or(buf.len(), |i| i + 1), end.is_some())
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => break,
            };
            reader.consume(used);
            if done {
                self.write(&line, cut);
                line.clear();
                cut = false;
            }
        }
        // 줄 중간에 프로세스가 끝났다. 끝 조각은 잘린 줄과 같게 다룬다.
        if !line.is_empty() {
            self.write(&line, true);
        }
    }

    fn write(&self, raw: &[u8], cut: bool) {
        let text = String::from_utf8_lossy(raw);
        let mut text = text.trim_end_matches(['\n', '\r']);
        if cut {
            // 잘린 끝의 키 조각은 길이가 모자라 가림 규칙을 빠져나갈 수 있어 통째로 버린다(퍼센트 인코딩 포함).
            text = text
                .trim_end_matches(|c: char| c == '%' || c.is_ascii() && is_token(c as u8))
                .trim_end();
        }
        let mut out = mask(text);
        out.push_str(if cut { " [truncated]\n" } else { "\n" });
        let mut file = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let _ = file.write_all(out.as_bytes());
    }
}

/// 파일 끝에서 최대 256KB·500줄을 다시 가려 읽는다. 파일이 없으면 None.
pub fn tail(path: &Path) -> Option<String> {
    let mut file = File::open(path).ok()?;
    let start = file.metadata().ok()?.len().saturating_sub(TAIL_BYTES);
    file.seek(SeekFrom::Start(start)).ok()?;
    let mut bytes = Vec::new();
    file.take(TAIL_BYTES).read_to_end(&mut bytes).ok()?;
    let text = String::from_utf8_lossy(&bytes);
    // 중간부터 읽었으면 앞이 잘린 첫 줄은 버린다.
    let text = match start {
        0 => &text[..],
        _ => text.split_once('\n').map_or("", |(_, rest)| rest),
    };
    let lines: Vec<&str> = text.lines().collect();
    let keep = &lines[lines.len().saturating_sub(TAIL_LINES)..];
    Some(keep.iter().map(|line| mask(line) + "\n").collect())
}

/// 키 모양 값, `Bearer` 뒤 값, 로컬 토큰 헤더 값을 `[REDACTED]`로 바꾼다.
/// runserver 접근 로그는 요청 경로를 퍼센트 인코딩된 채로 남겨(`Bearer%20…`, `%3Dsk-…`) 규칙을 비켜 가므로
/// 먼저 `%XX`를 풀어 쓴다. 한글 질의도 읽을 수 있게 된다. 결과를 다시 넣어도 같은 값이 나와서(멱등)
/// 읽을 때 한 번 더 가려도 화면과 디스크 파일이 같다.
pub fn mask(text: &str) -> String {
    let decoded = percent_decode(text.as_bytes());
    let text = String::from_utf8_lossy(&decoded);
    let bytes = text.as_bytes();
    let (mut out, mut copied, mut i) = (String::with_capacity(text.len()), 0, 0);
    while i < bytes.len() {
        match secret_at(bytes, i) {
            Some((start, end)) => {
                out.push_str(&text[copied..start]);
                out.push_str(REDACTED);
                (copied, i) = (end, end);
            }
            None => i += 1,
        }
    }
    out + &text[copied..]
}

// `%2520`처럼 여러 번 인코딩한 값도 더 풀 것이 없을 때까지 푼다(끝이 `%XX`가 될 때마다 다시 푼다).
// 줄바꿈 같은 제어 문자는 풀지 않아 한 기록이 한 줄로 남는다. 탭은 Bearer 구분자라 푼다.
fn percent_decode(raw: &[u8]) -> Vec<u8> {
    let hex = |b: u8| (b as char).to_digit(16);
    let mut out = Vec::with_capacity(raw.len());
    for &b in raw {
        out.push(b);
        while let &[.., b'%', high, low] = out.as_slice() {
            let (Some(high), Some(low)) = (hex(high), hex(low)) else {
                break;
            };
            let byte = (high * 16 + low) as u8;
            if byte.is_ascii_control() && byte != b'\t' {
                break;
            }
            out.truncate(out.len() - 3);
            out.push(byte);
        }
    }
    out
}

fn is_token(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b"-_.~+/=".contains(&b)
}

fn run_end(bytes: &[u8], from: usize, allowed: impl Fn(u8) -> bool) -> usize {
    from + bytes[from..].iter().take_while(|&&b| allowed(b)).count()
}

// 키가 낱말 첫머리에서 시작하는가(task-runner의 sk-는 아니다). 이스케이프(`\n`, `\x00`, `\u0022`, 풀지 않은
// `%0A`)나 ANSI 색(`ESC[31m`) 바로 뒤는 글자가 붙어 있어도 첫머리다.
fn starts_word(bytes: &[u8], i: usize) -> bool {
    let before = &bytes[..i];
    let n = before.len();
    if n == 0 || !(before[n - 1].is_ascii_alphanumeric() || before[n - 1] == b'_') {
        return true;
    }
    let escape = n >= 2 && before[n - 2] == b'\\';
    let numeric = [(&b"\\x"[..], 2), (b"\\u", 4), (b"\\U", 8), (b"%", 2)]
        .iter()
        .any(|&(mark, digits)| {
            n >= digits
                && before[n - digits..].iter().all(u8::is_ascii_hexdigit)
                && before[..n - digits].ends_with(mark)
        });
    // 숫자 매개변수는 끝이 글자일 때만 거슬러 읽는다. 숫자 줄마다 거슬러 읽으면 긴 숫자 줄에서 제곱 시간이 된다.
    let ansi = before[n - 1].is_ascii_alphabetic() && {
        let params = before[..n - 1]
            .iter()
            .rev()
            .take_while(|&&b| b.is_ascii_digit() || b == b';')
            .count();
        params > 0 && before[..n - 1 - params].ends_with(b"[")
    };
    escape || numeric || ansi
}

// 헤더 이름 뒤의 `: `, `=`, `': b'`, `': ['`, `': [b'`, `\": [\"`, `', '`를 건너뛴 값의 시작. 쉼표는 이름이 따옴표
// 안일 때만 구분자로 본다(`'X-…-Token', '값'` 튜플). `[`와 `b`는 따옴표 앞일 때만 건너뛰어 이미 가린
// `[REDACTED]`를 다시 가리지 않는다.
fn value_after_name(bytes: &[u8], mut j: usize) -> Option<usize> {
    let (mut separated, mut quoted) = (false, false);
    loop {
        match &bytes[j..] {
            [b':' | b'=', ..] => separated = true,
            [b',', ..] => separated |= quoted,
            [b'"' | b'\'', ..] => quoted = true,
            [b' ' | b'\t' | b'\\', ..]
            | [b'[' | b'b', b'"' | b'\'', ..]
            | [b'[', b'b' | b'\\', b'"' | b'\'', ..] => {}
            _ => return separated.then_some(j),
        }
        j += 1;
    }
}

// i에서 시작하는 가릴 값의 범위. 반환 범위는 ASCII 경계라 문자열을 잘라도 안전하다.
fn secret_at(bytes: &[u8], i: usize) -> Option<(usize, usize)> {
    let rest = &bytes[i..];
    if starts_word(bytes, i) {
        for prefix in KEY_PREFIXES {
            if rest.starts_with(prefix.as_bytes()) {
                let end = run_end(bytes, i + prefix.len(), is_token);
                if end - i - prefix.len() >= KEY_MIN_REST {
                    return Some((i, end));
                }
            }
        }
        if rest.len() > 6 && rest[..6].eq_ignore_ascii_case(b"bearer") {
            // `+`는 폼 인코딩된 공백이다.
            let value = run_end(bytes, i + 6, |b| b" \t+".contains(&b));
            let end = run_end(bytes, value, is_token);
            if value > i + 6 && end > value {
                return Some((value, end));
            }
        }
    }
    let named = rest.len() >= TOKEN_NAME.len()
        && rest
            .iter()
            .zip(TOKEN_NAME)
            .all(|(&b, &n)| b.eq_ignore_ascii_case(&n) || (n == b'-' && b == b'_'));
    if named {
        if let Some(value) = value_after_name(bytes, i + TOKEN_NAME.len()) {
            let end = run_end(bytes, value, is_token);
            if end > value {
                return Some((value, end));
            }
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    // 가짜 비밀값은 모두 LEAK를 품는다. 디스크·IPC 어디에도 LEAK가 남으면 유출이다.
    const SECRETS: [&str; 7] = [
        "S16P31ALEAK0000000000",
        "sk-proj-LEAK000000000000000000",
        "AIzaSyLEAK00000000000000000000000000",
        "ntn_LEAK00000000000000000000000000000",
        "secret_LEAK0000000000000000000000000",
        "Bearer eyJhbGciOiJIUzI1NiJ9.LEAK.sig",
        "X-Wikify-Local-Token: 0123LEAK4567",
    ];

    fn temp_dir() -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "wikify-logs-{}-{:?}",
            std::process::id(),
            std::time::SystemTime::now()
        ));
        let dir = PathBuf::from(dir.to_string_lossy().replace([':', ' '], "_"));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn read(dir: &Path, name: &str) -> String {
        fs::read_to_string(dir.join(name)).unwrap()
    }

    // 이 테스트 바이너리를 가짜 sidecar로 다시 실행한다. 이름은 크레이트 안 경로라 단독 rustc --test에서도 맞는다.
    fn fake_sidecar(mode: &str) -> Command {
        let module = module_path!().split_once("::").map_or("", |(_, m)| m);
        let mut cmd = Command::new(std::env::current_exe().unwrap());
        cmd.args([
            &format!("{module}::fake_sidecar_main"),
            "--exact",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env("WIKIFY_FAKE_SIDECAR", mode)
        .stdin(Stdio::null());
        cmd
    }

    fn put(stream: &mut impl Write, parts: &[&str]) {
        // 조각마다 flush해 OS 파이프에 따로 써지게 한다(키가 여러 write에 걸친다).
        for part in parts {
            stream.write_all(part.as_bytes()).unwrap();
            stream.flush().unwrap();
        }
    }

    #[test]
    #[ignore = "fake_sidecar가 자식 프로세스로 실행한다"]
    fn fake_sidecar_main() {
        let Ok(mode) = std::env::var("WIKIFY_FAKE_SIDECAR") else {
            return;
        };
        let mut out = io::stdout();
        if mode == "flood" {
            // 셸이 죽이기 전까지 쉬지 않고 쓴다.
            loop {
                put(
                    &mut out,
                    &["flood sk-proj-LEAK", "000000000000 Bearer LEAK", "tok\n"],
                );
            }
        }
        if mode == "shell" {
            // 가짜 셸: sidecar 출력을 기록하던 중 셸 자신이 비정상 종료한다.
            let dir = PathBuf::from(std::env::var_os("WIKIFY_FAKE_DIR").unwrap());
            let log = SidecarLog::open(&dir).unwrap();
            let _running = log.spawn(&mut fake_sidecar("flood")).unwrap();
            thread::sleep(Duration::from_millis(300));
            std::process::abort();
        }
        if mode == "orphan" {
            // 파이프를 물려받은 손자 프로세스를 남기고 먼저 끝난다.
            fake_sidecar("sleep").spawn().unwrap();
            put(&mut out, &["orphan parent done\n"]);
            std::process::exit(0);
        }
        if mode == "sleep" {
            thread::sleep(Duration::from_secs(5));
            return;
        }
        // 1) 한 키가 여러 write에 나뉜다. 쉬어 가며 써서 셸이 조각마다 따로 읽게 한다.
        for part in ["split key=sk-proj-LE", "AK0000", "0000000000 end\n"] {
            put(&mut out, &[part]);
            thread::sleep(Duration::from_millis(30));
        }
        // 2) 한 줄에 여러 키와 헤더.
        put(
            &mut out,
            &[&format!(
                "multi {} | {}\n",
                SECRETS.join(" , "),
                "Authorization: Bearer LEAKjwt"
            )],
        );
        // 3) 예외 문구와 중첩 페이로드(파이썬 dict·JSON·이스케이프된 JSON·WSGI 환경 변수).
        let mut err = io::stderr();
        put(&mut err, &[
            "Traceback (most recent call last):\n",
            "[22/Dec/2026 10:00:24] \"GET /api/nope/?Authorization=Bearer%20E2ELEAKpct&k=%3Dsk-proj-LEAK0000000000 HTTP/1.1\" 404 179\n",
            "ValueError: {'headers': {'X-Wikify-Local-Token': 'abcLEAK', 'Authorization': 'Bearer LEAKx'}, 'payload': {\"notion_token\": \"ntn_LEAK0000000000000000\"}}\n",
            "{\"detail\": \"{\\\"X-Wikify-Local-Token\\\": \\\"LEAKdef\\\"}\", 'HTTP_X_WIKIFY_LOCAL_TOKEN': 'LEAKwsgi', WIKIFY_LOCAL_TOKEN=LEAKenv}\n",
        ]);
        // 3b) 파이썬 repr의 bytes·리스트·튜플, 이스케이프·ANSI 색 바로 뒤의 키, 두 번 인코딩한 경로.
        put(&mut err, &[
            "{b'X-Wikify-Local-Token': b'LEAKbytes123'} {'X-Wikify-Local-Token': ['LEAKlist123']} ('X-Wikify-Local-Token', 'LEAKtuple12') {'X-Wikify-Local-Token': [b'LEAKlistbytes']} {\"X-Wikify-Local-Token\": [\"LEAKjsonlist\"]}\n",
            r"'line1\nsk-proj-LEAK0000000000' 'k\tS16P31ALEAK0000000' b'\x00sk-proj-LEAK000000000' \u0022sk-proj-LEAK0000000000",
            "\n\x1b[31msk-proj-LEAK0000000000\x1b[0m\n",
            "GET /?a=Bearer%2520LEAKdouble1&b=X-Wikify-Local-Token%253DLEAKdouble2&c=%0Ask-proj-LEAK00000000000 HTTP/1.1\n",
        ]);
        // 4) stdout·stderr를 동시에 대량으로, 줄마다 나눠 쓴다.
        let flood = |name: &'static str| {
            thread::spawn(move || {
                let mut s: Box<dyn Write> = if name == "out" {
                    Box::new(io::stdout())
                } else {
                    Box::new(io::stderr())
                };
                for n in 0..2000 {
                    put(
                        &mut s,
                        &[
                            &format!("{name} {n} AIzaSy"),
                            "LEAK0000000000000000",
                            "00000 ok\n",
                        ],
                    );
                }
            })
        };
        let (a, b) = (flood("out"), flood("err"));
        a.join().unwrap();
        b.join().unwrap();
        // 7) 아주 긴 줄. 자르는 지점(16KB)에 키가 걸치게 둔다.
        let long = format!(
            "long {} {}",
            "x".repeat(LINE_BYTES - 16),
            "sk-proj-LEAK0000000000000000 more\n"
        );
        put(&mut out, &[&long]);
        // 7) 줄 중간에 비정상 종료한다.
        put(&mut out, &["dying ntn_LEAK"]);
        std::process::exit(3);
    }

    #[test]
    fn child_output_reaches_disk_masked() {
        let dir = temp_dir();
        let log = SidecarLog::open(&dir).unwrap();
        let status = log.run(&mut fake_sidecar("all")).unwrap();
        assert_eq!(status.code(), Some(3));
        let disk = read(&dir, CURRENT);
        assert!(
            !disk.contains("LEAK"),
            "유출:\n{}",
            disk.lines()
                .filter(|l| l.contains("LEAK"))
                .collect::<Vec<_>>()
                .join("\n")
        );
        assert!(disk.contains("split key=[REDACTED] end\n"));
        assert!(disk.contains("Authorization: Bearer [REDACTED]\n"));
        assert!(disk.contains("?Authorization=Bearer [REDACTED]&k==[REDACTED] HTTP/1.1"));
        assert!(disk.contains("'X-Wikify-Local-Token': '[REDACTED]'"));
        assert!(disk.contains("'HTTP_X_WIKIFY_LOCAL_TOKEN': '[REDACTED]'"));
        assert!(disk.contains("WIKIFY_LOCAL_TOKEN=[REDACTED]}"));
        assert!(disk.contains("{b'X-Wikify-Local-Token': b'[REDACTED]'} {'X-Wikify-Local-Token': ['[REDACTED]']} ('X-Wikify-Local-Token', '[REDACTED]') {'X-Wikify-Local-Token': [b'[REDACTED]']} {\"X-Wikify-Local-Token\": [\"[REDACTED]\"]}\n"));
        assert!(disk
            .contains(r"'line1\n[REDACTED]' 'k\t[REDACTED]' b'\x00[REDACTED]' \u0022[REDACTED]"));
        assert!(disk.contains("\x1b[31m[REDACTED]\x1b[0m\n"));
        // 제어 문자(%0A)는 풀지 않아 한 기록이 한 줄로 남는다.
        assert!(disk.contains("GET /?a=Bearer [REDACTED]&b=X-Wikify-Local-Token=[REDACTED]&c=%0A[REDACTED] HTTP/1.1\n"));
        // 디스크의 모든 줄은 다시 가려도 그대로다. 그래서 get_logs 화면과 로그 폴더의 파일이 같다.
        for line in disk.lines() {
            assert_eq!(mask(line), line);
        }
        for name in ["out", "err"] {
            let intact = (0..2000)
                .filter(|n| disk.contains(&format!("\n{name} {n} [REDACTED] ok\n")))
                .count();
            assert_eq!(intact, 2000, "{name} 줄이 섞이거나 빠졌다");
        }
        let long = disk.lines().find(|l| l.starts_with("long ")).unwrap();
        assert!(long.len() <= LINE_BYTES + 20 && long.ends_with("x [truncated]"));
        assert!(disk.ends_with("dying [truncated]\n"));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn killed_child_leaves_no_secret_fragment() {
        let dir = temp_dir();
        let log = SidecarLog::open(&dir).unwrap();
        let (mut child, pumps) = log.spawn(&mut fake_sidecar("flood")).unwrap();
        thread::sleep(Duration::from_millis(300));
        child.kill().unwrap();
        child.wait().unwrap();
        for pump in pumps {
            pump.join().unwrap();
        }
        let disk = read(&dir, CURRENT);
        assert!(disk.contains("flood [REDACTED] Bearer [REDACTED]\n"));
        assert!(!disk.contains("LEAK"));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn shell_crash_keeps_masked_log_for_next_start() {
        let dir = temp_dir();
        let status = fake_sidecar("shell")
            .env("WIKIFY_FAKE_DIR", &dir)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .unwrap();
        assert!(!status.success());
        // 버퍼 없이 줄마다 바로 썼으므로 셸이 죽기 전까지의 줄이 디스크에 남아 있다.
        let crashed = read(&dir, CURRENT);
        assert!(crashed.contains("flood [REDACTED] Bearer [REDACTED]\n"));
        assert!(!crashed.contains("LEAK"));
        // 다음 기동이 그 로그를 직전 로그로 옮긴다.
        SidecarLog::open(&dir).unwrap();
        let prev = read(&dir, PREVIOUS);
        assert!(prev.contains("flood [REDACTED] Bearer [REDACTED]\n") && !prev.contains("LEAK"));
        assert_eq!(read(&dir, CURRENT), "");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn run_does_not_wait_for_a_grandchild_holding_the_pipes() {
        // 예전 `.status()`처럼 자식이 끝나면 돌아와야 한다. 손자(5초)를 기다리면 기동이 그만큼 멈춘다.
        let dir = temp_dir();
        let log = SidecarLog::open(&dir).unwrap();
        let started = Instant::now();
        assert!(log.run(&mut fake_sidecar("orphan")).unwrap().success());
        assert!(
            started.elapsed() < Duration::from_secs(3),
            "{:?}",
            started.elapsed()
        );
        assert!(read(&dir, CURRENT).contains("orphan parent done\n"));
        let _ = fs::remove_dir_all(dir);
    }

    #[test]
    fn restart_while_the_old_run_still_writes_leaves_no_holes() {
        // 기동이 겹치면(main.rs start_backend) 앞 실행의 스레드가 옛 핸들로 계속 쓴다.
        let dir = temp_dir();
        let old = SidecarLog::open(&dir).unwrap();
        for n in 0..50 {
            old.note(&format!("old run {n}"));
        }
        let new = SidecarLog::open(&dir).unwrap();
        new.note("new run");
        old.note("old run late");
        assert_eq!(
            read(&dir, CURRENT),
            "[wikify] new run\n[wikify] old run late\n"
        );
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn line_cap_keeps_exact_lines_and_drops_cut_fragments() {
        let dir = temp_dir();
        let log = SidecarLog::open(&dir).unwrap();
        let exact = "e".repeat(LINE_BYTES);
        // 키 조각에 %XX가 섞여도 조각 전체를 버린다.
        log.pump(io::Cursor::new(format!(
            "{exact}\r\n{exact}\ndying q=S16LE%41K"
        )));
        assert_eq!(
            read(&dir, CURRENT),
            format!("{exact}\n{exact}\ndying [truncated]\n")
        );
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn unwritable_log_still_drains_pipes() {
        // 디스크가 가득 차는 등 기록이 모두 실패해도 파이프를 계속 비워야 sidecar가 쓰다가 멈추지 않는다.
        let dir = temp_dir();
        fs::write(dir.join(CURRENT), "").unwrap();
        let read_only = File::open(dir.join(CURRENT)).unwrap();
        let log = SidecarLog(Arc::new(Mutex::new(read_only)));
        let status = log.run(&mut fake_sidecar("all")).unwrap();
        assert_eq!(status.code(), Some(3));
        assert_eq!(read(&dir, CURRENT), "");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn rotation_keeps_one_masked_previous_run() {
        let dir = temp_dir();
        // 처음 실행: 직전 로그가 없다.
        SidecarLog::open(&dir).unwrap().note("first run");
        assert!(!dir.join(PREVIOUS).exists());
        assert_eq!(tail(&dir.join(PREVIOUS)), None);
        // 업그레이드 전 버전이 가리지 않고 쓴 큰 로그(600줄 · 256KB 초과)도 가려서 끝부분만 남긴다.
        let old: String = (0..600)
            .map(|n| format!("{n} {} {}\n", SECRETS[n % 7], "y".repeat(500)))
            .collect();
        fs::write(dir.join(CURRENT), &old).unwrap();
        let log = SidecarLog::open(&dir).unwrap();
        log.note("second run");
        let prev = read(&dir, PREVIOUS);
        assert!(!prev.contains("LEAK"));
        assert!(prev.len() as u64 <= TAIL_BYTES && prev.lines().count() <= TAIL_LINES);
        assert!(
            prev.starts_with(|c: char| c.is_ascii_digit())
                && prev.ends_with(&format!("{}\n", "y".repeat(500)))
        );
        assert_eq!(read(&dir, CURRENT), "[wikify] second run\n");
        // 재시작: 방금 실행이 직전 로그가 된다.
        drop(log);
        SidecarLog::open(&dir).unwrap();
        assert_eq!(read(&dir, PREVIOUS), "[wikify] second run\n");
        assert_eq!(read(&dir, CURRENT), "");
        // sidecar.log가 사라져도 직전 로그는 지우지 않는다.
        fs::remove_file(dir.join(CURRENT)).unwrap();
        SidecarLog::open(&dir).unwrap();
        assert_eq!(read(&dir, PREVIOUS), "[wikify] second run\n");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn tail_limits_lines_and_bytes_and_masks_again() {
        let dir = temp_dir();
        let path = dir.join(CURRENT);
        let lines: String = (0..800)
            .map(|n| format!("line {n} sk-ant-LEAK00000000\n"))
            .collect();
        fs::write(&path, lines).unwrap();
        let text = tail(&path).unwrap();
        assert_eq!(text.lines().count(), TAIL_LINES);
        assert!(text.starts_with("line 300 [REDACTED]\n") && !text.contains("LEAK"));
        fs::write(&path, "z".repeat(300 * 1024) + "\nlast\n").unwrap();
        assert_eq!(tail(&path).unwrap(), "last\n");
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn long_digit_runs_mask_in_linear_time() {
        // 업그레이드 전 로그에는 줄 상한이 없다. 경계 검사가 줄마다 되돌아가 읽으면 기동과 get_logs가 몇십 초 멈춘다.
        let dir = temp_dir();
        fs::write(dir.join(CURRENT), "1".repeat(250 * 1024)).unwrap();
        let started = Instant::now();
        SidecarLog::open(&dir).unwrap();
        tail(&dir.join(PREVIOUS)).unwrap();
        assert!(
            started.elapsed() < Duration::from_secs(2),
            "{:?}",
            started.elapsed()
        );
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn mask_rules() {
        for secret in SECRETS {
            let masked = mask(&format!("a {secret} b"));
            assert!(
                !masked.contains("LEAK") && masked.contains(REDACTED),
                "{secret} -> {masked}"
            );
        }
        assert_eq!(mask(&mask(&SECRETS.join(" "))), mask(&SECRETS.join(" ")));
        // 키가 아닌 흔한 낱말은 남긴다.
        for plain in [
            "sk-learn task-runner risk-free",
            "load_secret_key(DJANGO_SECRET_KEY) secret_x",
            "BS16P31ALEAK0000000000",
            "missing X-Wikify-Local-Token header",
            "X-Wikify-Local-Token, rejecting request",
            "X-Wikify-Local-Token: [REDACTED]",
            r"'line\ntask-runner-production' [Ask-me-anything-please]",
            "GET /api/jobs/ HTTP/1.1 200 1234",
            "한글 로그 S16",
        ] {
            assert_eq!(mask(plain), plain);
        }
        // 여러 번 인코딩해도 끝까지 풀어, 가린 결과를 다시 가려도 같다(디스크 = 화면).
        for chain in [
            "Bearer%2520LEAKa",
            "X-Wikify-Local-Token%25253ALEAKb",
            "%252541sk-proj-LEAK0000000000",
            "%25%25%2541%0A%250A",
        ] {
            let once = mask(chain);
            assert_eq!(mask(&once), once, "{chain}");
        }
        assert_eq!(mask("Bearer%2520LEAKa"), "Bearer [REDACTED]");
        assert_eq!(mask("bearer\ttok.en"), "bearer\t[REDACTED]");
        assert_eq!(mask("키=AIzaSyLEAK00000000 끝"), "키=[REDACTED] 끝");
        // runserver 접근 로그는 요청 경로를 퍼센트 인코딩된 채로 남긴다(실앱 E2E에서 실제로 새어 나간 줄).
        assert_eq!(
            mask(
                r#"[22/Dec/2026 10:00:24] "GET /api/nope/?Authorization=Bearer%20E2ELEAKpct HTTP/1.1" 404 179"#
            ),
            r#"[22/Dec/2026 10:00:24] "GET /api/nope/?Authorization=Bearer [REDACTED] HTTP/1.1" 404 179"#
        );
        let encoded = mask("GET /?a=%22ntn_LEAK000000000000%22&b=X-Wikify-Local-Token%3ALEAKy&c=Bearer+LEAKz&q=%ED%95%9C%EA%B8%80");
        assert!(!encoded.contains("LEAK"), "{encoded}");
        assert!(encoded.ends_with("&q=한글"), "{encoded}");
    }
}
