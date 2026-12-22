//! sidecar 출력 기록 (docs/SPEC.md §1 문제 해결 로그). 줄 단위로 시크릿을 가린 뒤에만 디스크에 쓴다.

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write};
use std::path::Path;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};

pub const CURRENT: &str = "sidecar.log";
pub const PREVIOUS: &str = "sidecar.prev.log";
const TAIL_BYTES: u64 = 256 * 1024;
const TAIL_LINES: usize = 500;
const REDACTED: &str = "[REDACTED]";
// LLM 키(GMS·OpenAI·Anthropic·Gemini)와 Notion 토큰. 이보다 짧으면 낱말로 본다(sk-learn 등).
const KEY_PREFIXES: [&str; 5] = ["S16", "sk-", "AIza", "ntn_", "secret_"];
const KEY_MIN: usize = 16;
// 이 이름 뒤는 줄 끝까지 가린다. `_`는 `-`로 바꿔 비교한다(HTTP_X_WIKIFY_LOCAL_TOKEN 포함).
const HEADERS: [&str; 2] = ["bearer ", "wikify-local-token"];

#[derive(Clone)]
pub struct SidecarLog(Arc<Mutex<File>>);

impl SidecarLog {
    /// 직전 로그의 끝부분을 다시 가려 `sidecar.prev.log`로 남기고 빈 `sidecar.log`를 연다.
    pub fn open(dir: &Path) -> io::Result<Self> {
        let current = dir.join(CURRENT);
        if let Some(text) = tail(&current) {
            let _ = fs::write(dir.join(PREVIOUS), text);
        }
        // 덧붙이기 모드라야 앞 실행의 스레드가 늦게 쓴 줄이 빈 파일 앞에 NUL 구멍을 만들지 않는다.
        File::create(&current)?;
        let file = OpenOptions::new().append(true).open(current)?;
        Ok(Self(Arc::new(Mutex::new(file))))
    }

    /// stdout·stderr를 따로 읽는다. 한 파이프로 합치면 한 줄이 다른 스트림의 줄에 쪼개져 가림을 빠져나간다.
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

    /// 끝날 때까지 기다리고 남은 출력까지 기록한다.
    pub fn run(&self, cmd: &mut Command) -> io::Result<ExitStatus> {
        let (mut child, pumps) = self.spawn(cmd)?;
        let status = child.wait();
        for pump in pumps {
            let _ = pump.join();
        }
        status
    }

    /// 셸이 본 기동 실패 원인을 같은 파일에 남긴다.
    pub fn note(&self, message: &str) {
        self.write(&format!("[wikify] {message}"));
    }

    // 줄바꿈 없이 끊긴 마지막 조각은 키가 잘렸을 수 있어 버린다. 쓰기가 실패해도 파이프는 계속 비운다.
    fn pump(&self, pipe: impl Read) {
        let mut reader = BufReader::new(pipe);
        let mut line = Vec::new();
        while reader.read_until(b'\n', &mut line).is_ok() && line.ends_with(b"\n") {
            self.write(&String::from_utf8_lossy(&line));
            line.clear();
        }
    }

    fn write(&self, line: &str) {
        let line = mask(line.trim_end()) + "\n";
        let mut file = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let _ = file.write_all(line.as_bytes());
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
    let lines: Vec<&str> = text.lines().skip(usize::from(start > 0)).collect();
    let keep = &lines[lines.len().saturating_sub(TAIL_LINES)..];
    Some(keep.iter().map(|line| mask(line) + "\n").collect())
}

/// 키 모양 값은 그 값만, 인증 헤더는 이름 뒤를 줄 끝까지 `[REDACTED]`로 바꾼다.
pub fn mask(line: &str) -> String {
    let lower = line.to_ascii_lowercase().replace('_', "-"); // 바이트 위치는 그대로다
    let header = HEADERS
        .iter()
        .filter_map(|name| Some(lower.find(name)? + name.len()))
        .min();
    let (mut rest, value) = line.split_at(header.unwrap_or(line.len()));
    let mut out = String::new();
    while let Some(start) = KEY_PREFIXES.iter().filter_map(|p| rest.find(p)).min() {
        let is_key = |b: &u8| b.is_ascii_alphanumeric() || b"-_".contains(b);
        let end = start + rest[start..].bytes().take_while(is_key).count();
        out += &rest[..start];
        out += if end - start >= KEY_MIN {
            REDACTED
        } else {
            &rest[start..end]
        };
        rest = &rest[end..];
    }
    out += rest;
    out += if value.is_empty() { "" } else { REDACTED };
    // httpx는 요청 URL을 통째로 남긴다. 쿼리의 서명·공유 토큰만 가리고 주소와 상태 코드는 남긴다.
    let words = out.split(' ').map(|word| match word.split_once('?') {
        Some((url, _)) if url.contains("://") => format!("{url}?{REDACTED}"),
        _ => word.to_string(),
    });
    words.collect::<Vec<_>>().join(" ")
}

#[cfg(test)]
mod tests {
    use super::*;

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

    fn temp_dir(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("wikify-logs-{}-{name}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn masks_secrets_and_keeps_plain_words() {
        for secret in SECRETS {
            for line in [
                secret.to_string(),
                format!("{{'a': b'{secret}'}}"),
                format!("\\n{secret}"),
            ] {
                let masked = mask(&line);
                assert!(
                    !masked.contains("LEAK") && masked.contains(REDACTED),
                    "{masked}"
                );
                assert_eq!(mask(&masked), masked);
            }
        }
        assert_eq!(
            mask("GET https://s3.example/a.png?X-Amz-Signature=LEAK \"HTTP/1.1 403 Forbidden\""),
            "GET https://s3.example/a.png?[REDACTED] \"HTTP/1.1 403 Forbidden\""
        );
        for plain in [
            "sk-learn task-runner secret_key",
            "\"GET /api/jobs/ HTTP/1.1\" 200",
            "한글 S16",
        ] {
            assert_eq!(mask(plain), plain);
        }
    }

    #[test]
    #[ignore = "아래 테스트가 가짜 sidecar로 실행한다"]
    fn fake_sidecar() {
        for secret in SECRETS {
            println!("out {secret}");
            eprintln!("err {secret}");
        }
        eprint!("cut ntn_LEAK");
        std::process::exit(3);
    }

    #[test]
    fn child_output_reaches_disk_masked_and_survives_restart() {
        let dir = temp_dir("child");
        let me = std::env::current_exe().unwrap();
        let log = SidecarLog::open(&dir).unwrap();
        let mut cmd = Command::new(me);
        cmd.args(["fake_sidecar", "--ignored", "--nocapture"]);
        assert_eq!(log.run(&mut cmd).unwrap().code(), Some(3));
        log.note("migrate failed");
        let disk = fs::read_to_string(dir.join(CURRENT)).unwrap();
        assert!(!disk.contains("LEAK"), "{disk}");
        assert_eq!(disk.matches("out ").count(), 7);
        assert_eq!(disk.matches("err ").count(), 7);
        assert!(disk.ends_with("[wikify] migrate failed\n"));
        SidecarLog::open(&dir).unwrap();
        assert_eq!(tail(&dir.join(PREVIOUS)), Some(disk));
        assert_eq!(tail(&dir.join(CURRENT)), Some(String::new()));
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn rotation_masks_and_caps_the_log_of_an_older_version() {
        let dir = temp_dir("rotate");
        let old: String = (0..600)
            .map(|n| format!("{n} {} {}\n", SECRETS[n % 7], "y".repeat(500)))
            .collect();
        fs::write(dir.join(CURRENT), old).unwrap();
        SidecarLog::open(&dir).unwrap();
        let prev = fs::read_to_string(dir.join(PREVIOUS)).unwrap();
        assert!(!prev.contains("LEAK") && prev.contains("\n599 "));
        assert!(prev.len() as u64 <= TAIL_BYTES && prev.lines().count() <= TAIL_LINES);
        fs::write(dir.join(CURRENT), "x\n".repeat(600)).unwrap();
        assert_eq!(
            tail(&dir.join(CURRENT)).unwrap().lines().count(),
            TAIL_LINES
        );
        fs::remove_dir_all(dir).unwrap();
    }
}
