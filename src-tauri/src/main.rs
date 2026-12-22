#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod logs;

use std::fs;
use std::io::Read;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::http::{Request, Response, StatusCode};
use tauri::webview::{NewWindowResponse, WebviewWindowBuilder};
use tauri::{AppHandle, Manager, RunEvent};
use tauri_plugin_dialog::DialogExt;

use logs::SidecarLog;

const TOKEN_HEADER: &str = "X-Wikify-Local-Token";
const KEYRING_SERVICE: &str = "Wikify";
const KEYRING_USER: &str = "settings";
// Docker 없이 앱 데이터 폴더의 SQLite 파일에 저장·검색한다. 키워드 임계값은 FTS5 BM25 척도 보정값이라
// SEARCH_BACKEND와 함께 고정한다(docs/VERIFICATION_REPORT.md §9). .env.example 기본값과 같아야 한다.
const DESKTOP_SEARCH_ENV: [(&str, &str); 3] = [
    ("DB", "sqlite"),
    ("SEARCH_BACKEND", "sqlite"),
    ("RAG_SCORE_THRESHOLD_KEYWORD", "0.73"),
];

#[derive(Default)]
struct Backend {
    child: Option<Child>,
    port: u16,
    token: String,
}

#[derive(Serialize, Deserialize, Default, Clone)]
// 빠진 칸은 defaults()로 채운다. auto_dreaming은 false가 기본값이 아니라 비어 있음과 구별되지 않는다.
#[serde(default = "defaults", deny_unknown_fields)]
struct Preferences {
    llm_model: String,
    embedding_backend: String,
    local_folder: String,
    auto_dreaming: bool,
    dreaming_time: String,
    topic_folder: String,
    theme: String,
    shortcuts: std::collections::BTreeMap<String, String>,
}

// Keychain 항목 하나에 두 키를 함께 둔다. 하나를 바꿀 때도 항목을 통째로 쓰므로 나머지 키를 이어받아야 한다.
#[derive(Serialize, Deserialize, Default, Clone)]
struct Keys {
    llm_api_key: String,
    #[serde(default)]
    notion_api_key: String,
    // 일반 설정이 섞여 있던 예전 항목의 나머지 칸
    #[serde(flatten, skip_serializing)]
    legacy: serde_json::Map<String, serde_json::Value>,
}

struct StoredSettings {
    keys: Keys,
    prefs: Preferences,
}

#[derive(Serialize)]
struct PublicSettings {
    has_llm_api_key: bool,
    has_notion_api_key: bool,
    #[serde(flatten)]
    prefs: Preferences,
    defaults: Preferences,
}

#[derive(Deserialize)]
struct SettingsInput {
    llm_api_key: String,
    clear_key: bool,
    reset_data: bool,
    #[serde(flatten)]
    prefs: Preferences,
}

fn defaults() -> Preferences {
    Preferences {
        theme: "system".into(),
        embedding_backend: "api".into(),
        auto_dreaming: true,
        dreaming_time: "02:00".into(),
        shortcuts: [
            ("search", "Mod+K"),
            ("settings", "Mod+,"),
            ("edit", "Mod+E"),
        ]
        .map(|(k, v)| (k.into(), v.into()))
        .into(),
        ..Default::default()
    }
}

fn normalize(mut prefs: Preferences) -> Result<Preferences, String> {
    let base = defaults();
    if prefs.embedding_backend.is_empty() {
        prefs.embedding_backend = base.embedding_backend;
    }
    validate_backend(&prefs.embedding_backend)?;
    local_source_roots(&prefs.local_folder)?;
    if prefs.dreaming_time.is_empty() {
        prefs.dreaming_time = base.dreaming_time;
    }
    // 못 읽는 시각이면 엔진이 뜨지 않는데, 그 화면에는 설정으로 가는 길이 없다.
    if !matches!(
        prefs.dreaming_time.as_bytes(),
        [b'0' | b'1', b'0'..=b'9', b':', b'0'..=b'5', b'0'..=b'9']
            | [b'2', b'0'..=b'3', b':', b'0'..=b'5', b'0'..=b'9']
    ) {
        return Err("INVALID_TIME".into());
    }
    if prefs.theme.is_empty() {
        prefs.theme = base.theme;
    }
    if !matches!(prefs.theme.as_str(), "light" | "dark" | "system") {
        return Err("INVALID_THEME".into());
    }
    for (name, value) in base.shortcuts {
        prefs.shortcuts.entry(name).or_insert(value);
    }
    let mut keys = std::collections::HashSet::new();
    if prefs.shortcuts.len() != 3
        || !prefs.shortcuts.values().all(|v| {
            v.strip_prefix("Mod+").is_some_and(|s| {
                s.len() == 1
                    && (s == ","
                        || s.as_bytes()[0].is_ascii_uppercase()
                        || s.as_bytes()[0].is_ascii_digit())
            }) && keys.insert(v)
        })
    {
        return Err("INVALID_SHORTCUT".into());
    }
    Ok(prefs)
}

fn diff(prefs: &Preferences) -> serde_json::Value {
    let mut value = serde_json::json!(prefs);
    let base = serde_json::json!(defaults());
    value["shortcuts"]
        .as_object_mut()
        .unwrap()
        .retain(|k, v| base["shortcuts"][k] != *v);
    if value["shortcuts"] == serde_json::json!({}) {
        value.as_object_mut().unwrap().remove("shortcuts");
    }
    value
        .as_object_mut()
        .unwrap()
        .retain(|k, v| k == "shortcuts" || base[k] != *v);
    value
}

fn parse_env(text: &str) -> Vec<(String, String)> {
    text.lines()
        .map(str::trim)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .filter_map(|line| line.split_once('='))
        .map(|(key, value)| (key.trim().to_string(), value.to_string()))
        .collect()
}

fn is_api_path(path: &str) -> bool {
    path.starts_with("/api/")
}

fn validate_backend(value: &str) -> Result<(), String> {
    match value {
        "api" | "local" => Ok(()),
        _ => Err("INVALID_EMBEDDING_BACKEND".into()),
    }
}

// LOCAL_SOURCE_ROOTS는 쉼표 구분이라 경로에 쉼표가 있으면 sidecar 설정 파싱이 깨진다.
fn local_source_roots(folder: &str) -> Result<String, String> {
    if folder.is_empty() {
        Ok(String::new())
    } else if folder.contains(',') {
        Err("INVALID_FOLDER".into())
    } else {
        Ok(format!("desktop={folder}"))
    }
}

fn random_hex(bytes: usize) -> String {
    let mut buf = vec![0u8; bytes];
    getrandom::fill(&mut buf).expect("OS random source unavailable");
    buf.iter().map(|b| format!("{b:02x}")).collect()
}

fn keyring_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new(KEYRING_SERVICE, KEYRING_USER).map_err(|_| "KEYCHAIN_FAILED".to_string())
}

fn data_path(app: &AppHandle) -> Result<PathBuf, String> {
    let dir = app
        .path()
        .local_data_dir()
        .map_err(|_| "SETTINGS_FAILED")?
        .join(if cfg!(target_os = "linux") {
            "wikify"
        } else {
            "Wikify"
        });
    fs::create_dir_all(&dir).map_err(|_| "SETTINGS_FAILED")?;
    Ok(dir)
}

fn write_preferences(dir: &Path, prefs: &Preferences) -> Result<(), String> {
    let temp = dir.join("settings.json.tmp");
    let bytes = serde_json::to_vec_pretty(&diff(prefs)).map_err(|_| "SETTINGS_FAILED")?;
    fs::write(&temp, &bytes)
        .and_then(|_| fs::rename(&temp, dir.join("settings.json")))
        .map_err(|_| "SETTINGS_FAILED")?;
    if fs::read(dir.join("settings.json")).map_err(|_| "SETTINGS_FAILED")? != bytes {
        return Err("SETTINGS_FAILED".into());
    }
    Ok(())
}

fn store_keys(keys: &Keys) -> Result<(), String> {
    let json = serde_json::to_string(keys).map_err(|_| "KEYCHAIN_FAILED")?;
    keyring_entry()?
        .set_password(&json)
        .map_err(|_| "KEYCHAIN_FAILED".into())
}

// 설정 저장이 바꿀 키. 빈 LLM 키는 유지하고(None), clear는 두 키를 모두 지운다.
fn changed_keys(old: Keys, llm_api_key: String, clear: bool) -> Option<Keys> {
    if clear {
        Some(Keys::default())
    } else if llm_api_key.is_empty() {
        None
    } else {
        Some(Keys { llm_api_key, ..old })
    }
}

fn with_notion_token(old: Keys, token: &str) -> Keys {
    Keys {
        notion_api_key: token.trim().into(),
        ..old
    }
}

// 전체 초기화: 앱이 만든 DB·검색 색인·Notion 이미지 사본·기본 토픽 폴더만 지운다. 사용자가 고른 폴더와 models/는 건드리지 않는다.
fn reset_data(dir: &Path) -> Result<(), String> {
    let gone = |r: std::io::Result<()>| match r {
        Err(e) if e.kind() != std::io::ErrorKind::NotFound => Err("SETTINGS_FAILED".to_string()),
        _ => Ok(()),
    };
    // 색인을 DB보다, WAL을 본 파일보다 먼저 지운다. 중간에 실패해도 남은 DB가 옛 WAL이나 옛 색인과 짝지어지지 않는다.
    for db in ["search.sqlite3", "wikify.sqlite3"] {
        for suffix in ["-wal", "-shm", ""] {
            gone(fs::remove_file(dir.join(format!("{db}{suffix}"))))?;
        }
    }
    gone(fs::remove_dir_all(dir.join("media")))?;
    gone(fs::remove_dir_all(dir.join("topics")))
}

fn load_settings(app: &AppHandle) -> Result<StoredSettings, String> {
    let mut keys: Keys = match keyring_entry()?.get_password() {
        Ok(json) => serde_json::from_str(&json).map_err(|_| "KEYCHAIN_FAILED")?,
        Err(keyring::Error::NoEntry) => Keys::default(),
        Err(_) => return Err("KEYCHAIN_FAILED".into()),
    };
    let dir = data_path(app)?;
    let legacy = std::mem::take(&mut keys.legacy);
    let mixed = !legacy.is_empty();
    let prefs = normalize(match fs::read(dir.join("settings.json")) {
        Ok(bytes) => serde_json::from_slice(&bytes).map_err(|_| "SETTINGS_FAILED")?,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            serde_json::from_value(legacy.into()).map_err(|_| "SETTINGS_FAILED")?
        }
        Err(_) => return Err("SETTINGS_FAILED".into()),
    })?;
    if mixed {
        write_preferences(&dir, &prefs)?;
        store_keys(&keys)?;
    }
    Ok(StoredSettings { keys, prefs })
}

// Windows에서 GUI 앱이 콘솔 프로그램을 띄우면 빈 터미널 창이 함께 열리고, 사용자가 그 창을 닫으면 sidecar가 죽는다.
fn hidden_command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    #[cfg_attr(not(windows), allow(unused_mut))]
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut cmd, 0x0800_0000); // CREATE_NO_WINDOW
    cmd
}

fn kill_tree(child: &mut Child) {
    #[cfg(unix)]
    let _ = Command::new("kill")
        .args(["-TERM", &format!("-{}", child.id())])
        .status();
    #[cfg(windows)]
    let _ = hidden_command("taskkill")
        .args(["/PID", &child.id().to_string(), "/T", "/F"])
        .status();
    let _ = child.wait();
}

fn stop_backend(app: &AppHandle) {
    let state = app.state::<Mutex<Backend>>();
    let mut backend = state.lock().unwrap_or_else(|e| e.into_inner());
    if let Some(mut child) = backend.child.take() {
        kill_tree(&mut child);
    }
    backend.port = 0;
    backend.token.clear();
}

fn sidecar_command(exe: &Path, env: &[(String, String)], data_dir: &Path) -> Command {
    let mut cmd = hidden_command(exe);
    cmd.envs(env.iter().map(|(k, v)| (k, v)))
        .current_dir(data_dir)
        .stdin(Stdio::null());
    cmd
}

fn start_backend_blocking(app: &AppHandle) -> Result<(), String> {
    stop_backend(app);

    let resource_dir = app
        .path()
        .resource_dir()
        .map_err(|_| "SIDECAR_FAILED".to_string())?;

    // backend/search_rag/local_embedding.py의 model_dir() 기준 폴더와 같아야 로컬 임베딩 모델을 공유한다.
    let data_dir = data_path(app)?;
    let log = SidecarLog::open(&data_dir).map_err(|_| "SIDECAR_FAILED".to_string())?;
    // 셸만 아는 실패 원인도 같은 로그 끝에 남긴다. 기동 실패 화면은 Django 없이 get_logs로 읽는다.
    let fail = |reason: String| {
        log.note(&reason);
        "SIDECAR_FAILED".to_string()
    };

    let settings = load_settings(app).map_err(|e| fail(format!("settings: {e}")))?;
    let token = random_hex(32);
    let backend = settings.prefs.embedding_backend.clone();
    let mut env =
        parse_env(&fs::read_to_string(resource_dir.join(".env.example")).unwrap_or_default());
    env.extend([
        ("DJANGO_DEBUG".into(), "false".into()),
        ("DJANGO_SECRET_KEY".into(), random_hex(32)),
        ("INTERNAL_API_TOKEN".into(), random_hex(32)),
        ("WIKIFY_LOCAL_TOKEN".into(), token.clone()),
        ("DEV_BYPASS_AUTH".into(), "true".into()),
        ("LLM_API_KEY".into(), settings.keys.llm_api_key.clone()),
        ("LLM_MODEL".into(), settings.prefs.llm_model.clone()),
        ("EMBEDDING_BACKEND".into(), backend.clone()),
        (
            "SQLITE_PATH".into(),
            data_dir
                .join("wikify.sqlite3")
                .to_string_lossy()
                .into_owned(),
        ),
        (
            "LOCAL_MEDIA_ROOT".into(),
            data_dir.join("media").to_string_lossy().into_owned(),
        ),
        (
            "LOCAL_SOURCE_ROOTS".into(),
            local_source_roots(&settings.prefs.local_folder).unwrap_or_default(),
        ),
        // 비어 있어도 넣는다. 셸을 띄운 환경에 같은 이름이 있으면 그 값이 새어 들어간다.
        (
            "NOTION_API_TOKEN".into(),
            settings.keys.notion_api_key.clone(),
        ),
        (
            "TOPIC_MARKDOWN_ROOT".into(),
            settings.prefs.topic_folder.clone(),
        ),
        (
            "WIKIFY_AUTO_DREAMING".into(),
            settings.prefs.auto_dreaming.to_string(),
        ),
        (
            "WIKIFY_DREAMING_TIME_KST".into(),
            settings.prefs.dreaming_time.clone(),
        ),
    ]);
    env.extend(DESKTOP_SEARCH_ENV.map(|(key, value)| (key.into(), value.into())));
    if backend == "local" {
        // 로컬 Qwen3 임베딩 cosine 분포 보정값 (docs/VERIFICATION_REPORT.md §3.3, SQLite에서도 같음 §9).
        env.push(("RAG_SCORE_THRESHOLD_VECTOR".into(), "0.735".into()));
    }

    let exe = resource_dir
        .join("wikify-backend")
        .join(format!("wikify-backend{}", std::env::consts::EXE_SUFFIX));
    match log.run(sidecar_command(&exe, &env, &data_dir).args(["migrate", "--noinput"])) {
        Ok(status) if status.success() => {}
        Ok(status) => return Err(fail(format!("migrate failed: {status}"))),
        Err(e) => return Err(fail(format!("migrate could not start: {e}"))),
    }
    if backend == "local" {
        // 모델은 번들이 아니라 data_dir/models에 받으며, 실패해도 기동은 계속한다(원인은 sidecar.log).
        match log.run(sidecar_command(&exe, &env, &data_dir).arg("download_embedding_model")) {
            Ok(status) if status.success() => {}
            Ok(status) => log.note(&format!("model download failed, continuing: {status}")),
            Err(e) => log.note(&format!("model download could not start, continuing: {e}")),
        }
    }

    let port = TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map_err(|e| fail(format!("no free local port: {e}")))?
        .port();
    let mut cmd = sidecar_command(&exe, &env, &data_dir);
    // stdin 쓰기 끝을 Child에 묶어 두면 셸이 비정상 종료될 때 EOF를 받은 sidecar가 스스로 종료한다(Windows는 셸 프로세스를 기다린다).
    cmd.args(["runserver", "--noreload", &format!("127.0.0.1:{port}")])
        .stdin(Stdio::piped());
    #[cfg(unix)]
    std::os::unix::process::CommandExt::process_group(&mut cmd, 0);
    let (mut child, _) = log
        .spawn(&mut cmd)
        .map_err(|e| fail(format!("runserver could not start: {e}")))?;

    let agent = ureq::AgentBuilder::new()
        .timeout(Duration::from_secs(2))
        .build();
    let url = format!("http://127.0.0.1:{port}/api/health/");
    let deadline = Instant::now() + Duration::from_secs(60);
    loop {
        let stopped = match child.try_wait() {
            Ok(None) if Instant::now() < deadline => None,
            Ok(None) => Some("/api/health/ did not respond within 60 s".to_string()),
            Ok(Some(status)) => Some(format!("runserver exited before /api/health/: {status}")),
            Err(e) => Some(format!("runserver state unknown: {e}")),
        };
        if let Some(reason) = stopped {
            kill_tree(&mut child);
            return Err(fail(reason));
        }
        if matches!(agent.get(&url).set(TOKEN_HEADER, &token).call(), Ok(r) if r.status() == 200) {
            break;
        }
        thread::sleep(Duration::from_millis(300));
    }

    let state = app.state::<Mutex<Backend>>();
    let mut current = state.lock().unwrap_or_else(|e| e.into_inner());
    // 동시에 두 번 호출된 경우 먼저 등록된 sidecar를 정리한다.
    if let Some(mut old) = current.child.take() {
        kill_tree(&mut old);
    }
    *current = Backend {
        child: Some(child),
        port,
        token,
    };
    Ok(())
}

#[tauri::command]
async fn start_backend(app: AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || start_backend_blocking(&app))
        .await
        .map_err(|_| "SIDECAR_FAILED".to_string())?
}

#[tauri::command]
fn get_settings(app: AppHandle) -> Result<PublicSettings, String> {
    let settings = load_settings(&app)?;
    Ok(PublicSettings {
        has_llm_api_key: !settings.keys.llm_api_key.is_empty(),
        has_notion_api_key: !settings.keys.notion_api_key.is_empty(),
        prefs: settings.prefs,
        defaults: defaults(),
    })
}

#[tauri::command]
fn save_settings(app: AppHandle, settings: SettingsInput) -> Result<(), String> {
    let old = load_settings(&app)?;
    let prefs = normalize(settings.prefs)?;
    // 폴더는 네이티브 선택기로 고른 값만 받는다.
    for (new, old) in [
        (&prefs.local_folder, &old.prefs.local_folder),
        (&prefs.topic_folder, &old.prefs.topic_folder),
    ] {
        if !new.is_empty() && new != old {
            return Err("INVALID_FOLDER".into());
        }
    }
    let dir = data_path(&app)?;
    write_preferences(&dir, &prefs)?;
    if let Some(keys) = changed_keys(old.keys, settings.llm_api_key, settings.clear_key) {
        if let Err(e) = store_keys(&keys) {
            write_preferences(&dir, &old.prefs)?;
            return Err(e);
        }
    }
    if settings.reset_data {
        // 파일을 쥔 sidecar를 먼저 멈춘다. 다시 켜는 것은 화면을 새로 읽은 뒤의 start_backend가 맡는다.
        stop_backend(&app);
        reset_data(&dir)?;
    }
    Ok(())
}

// Notion 토큰 보관 동의(빈 값이면 철회). LLM 키는 그대로 두고, 엔진에는 다음 기동 때 들어간다.
#[tauri::command]
fn save_notion_token(app: AppHandle, token: String) -> Result<(), String> {
    store_keys(&with_notion_token(load_settings(&app)?.keys, &token))
}

#[derive(Serialize)]
struct Logs {
    current: String,
    previous: String,
}

// 셸이 파일을 바로 읽으므로 sidecar가 뜨지 않아도 볼 수 있다. 읽을 때도 한 번 더 가린다.
#[tauri::command]
fn get_logs(app: AppHandle) -> Result<Logs, String> {
    let dir = data_path(&app)?;
    let read = |name| logs::tail(&dir.join(name)).unwrap_or_default();
    Ok(Logs {
        current: read(logs::CURRENT),
        previous: read(logs::PREVIOUS),
    })
}

fn open_in_os(windows: &[&str], target: impl AsRef<std::ffi::OsStr>) -> Result<(), String> {
    let opener = if cfg!(windows) {
        windows
    } else if cfg!(target_os = "macos") {
        &["open"]
    } else {
        &["xdg-open"]
    };
    Command::new(opener[0])
        .args(&opener[1..])
        .arg(target)
        .spawn()
        .map(drop)
        .map_err(|_| "OPEN_FAILED".into())
}

#[tauri::command]
fn open_log_dir(app: AppHandle) -> Result<(), String> {
    open_in_os(&["explorer"], data_path(&app)?)
}

// 앱 화면의 주소는 macOS·Linux가 tauri://localhost, Windows가 http://tauri.localhost, 개발 중에는 localhost다.
fn is_external(url: &tauri::Url) -> bool {
    let host = url.host_str();
    let app = host == Some("tauri.localhost") || (tauri::is_dev() && host == Some("localhost"));
    matches!(url.scheme(), "http" | "https") && !app
}

// 바깥 주소는 기본 브라우저로 넘긴다. 앱 창을 덮은 페이지는 wikify:// 프록시로 로컬 API를 부를 수 있다.
fn open_external(url: &tauri::Url) -> bool {
    let external = is_external(url);
    if external {
        // explorer는 쉼표나 등호가 든 주소를 자기 옵션으로 읽을 수 있다.
        let _ = open_in_os(&["rundll32", "url.dll,FileProtocolHandler"], url.as_str());
    }
    external
}

// 앱 데이터 폴더 안은 받지 않는다. 전체 초기화가 topics/·media/를 지울 때 사용자가 고른 폴더까지 지운다.
fn picked_folder(data_dir: &Path, path: &Path) -> Result<String, String> {
    if path.starts_with(data_dir) {
        return Err("INVALID_FOLDER".into());
    }
    Ok(path.to_string_lossy().into_owned())
}

async fn pick_folder(app: &AppHandle) -> Result<Option<String>, String> {
    // blocking 다이얼로그는 메인 스레드에서 부르면 교착되므로 별도 스레드에서 연다.
    let handle = app.clone();
    let picked =
        tauri::async_runtime::spawn_blocking(move || handle.dialog().file().blocking_pick_folder())
            .await
            .map_err(|_| "DIALOG_FAILED".to_string())?;
    let Some(picked) = picked else {
        return Ok(None);
    };
    let path = picked
        .into_path()
        .map_err(|_| "INVALID_FOLDER".to_string())?;
    picked_folder(&data_path(app)?, &path).map(Some)
}

#[tauri::command]
async fn pick_local_folder(app: AppHandle) -> Result<Option<String>, String> {
    let Some(folder) = pick_folder(&app).await? else {
        return Ok(None);
    };
    local_source_roots(&folder)?;
    let mut prefs = load_settings(&app)?.prefs;
    prefs.local_folder = folder.clone();
    write_preferences(&data_path(&app)?, &prefs)?;
    Ok(Some(folder))
}

#[tauri::command]
async fn pick_topic_folder(app: AppHandle) -> Result<Option<String>, String> {
    let Some(folder) = pick_folder(&app).await? else {
        return Ok(None);
    };
    let mut prefs = load_settings(&app)?.prefs;
    prefs.topic_folder = folder.clone();
    write_preferences(&data_path(&app)?, &prefs)?;
    Ok(Some(folder))
}

#[tauri::command]
async fn export_wiki(app: AppHandle, page_id: Option<String>) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let extension = if page_id.is_some() { "md" } else { "zip" };
        let Some(file) = app
            .dialog()
            .file()
            .add_filter("Markdown", &[extension])
            .set_file_name(format!("Wikify.{extension}"))
            .blocking_save_file()
        else {
            return Ok(());
        };
        let target = file.into_path().map_err(|_| "EXPORT_FAILED")?;
        if target.extension().and_then(|s| s.to_str()) != Some(extension) {
            return Err("EXPORT_FAILED".to_string());
        }
        let dir = data_path(&app)?;
        let resources = app.path().resource_dir().map_err(|_| "EXPORT_FAILED")?;
        let exe = resources
            .join("wikify-backend")
            .join(format!("wikify-backend{}", std::env::consts::EXE_SUFFIX));
        let mut cmd = hidden_command(exe);
        cmd.current_dir(&dir)
            .envs(parse_env(
                &fs::read_to_string(resources.join(".env.example")).map_err(|_| "EXPORT_FAILED")?,
            ))
            .env("DJANGO_SECRET_KEY", random_hex(32))
            .env("INTERNAL_API_TOKEN", random_hex(32))
            .env("DJANGO_DEBUG", "false")
            .env("DEV_BYPASS_AUTH", "false")
            .env("DB", "sqlite")
            .env("SQLITE_PATH", dir.join("wikify.sqlite3"))
            .arg("export_wiki")
            .arg(target)
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        if let Some(id) = page_id {
            cmd.arg("--page-id").arg(id);
        }
        if !cmd.status().map_err(|_| "EXPORT_FAILED")?.success() {
            return Err("EXPORT_FAILED".into());
        }
        Ok(())
    })
    .await
    .map_err(|_| "EXPORT_FAILED")?
}

fn simple_response(status: StatusCode) -> Response<Vec<u8>> {
    Response::builder()
        .status(status)
        .header("Access-Control-Allow-Origin", "*")
        .body(Vec::new())
        .unwrap_or_default()
}

fn proxy(port: u16, token: &str, request: &Request<Vec<u8>>) -> Response<Vec<u8>> {
    let path = request
        .uri()
        .path_and_query()
        .map(|p| p.as_str())
        .unwrap_or("/");
    let mut upstream = ureq::request(
        request.method().as_str(),
        &format!("http://127.0.0.1:{port}{path}"),
    )
    .set(TOKEN_HEADER, token);
    for name in ["Content-Type", "Authorization", "Accept"] {
        if let Some(value) = request.headers().get(name).and_then(|v| v.to_str().ok()) {
            upstream = upstream.set(name, value);
        }
    }
    let body = request.body();
    let result = if body.is_empty() {
        upstream.call()
    } else {
        upstream.send_bytes(body)
    };
    let response = match result {
        Ok(r) | Err(ureq::Error::Status(_, r)) => r,
        Err(ureq::Error::Transport(_)) => return simple_response(StatusCode::SERVICE_UNAVAILABLE),
    };
    let status = StatusCode::from_u16(response.status()).unwrap_or(StatusCode::BAD_GATEWAY);
    let content_type = response.header("Content-Type").map(str::to_string);
    let mut bytes = Vec::new();
    if response.into_reader().read_to_end(&mut bytes).is_err() {
        return simple_response(StatusCode::BAD_GATEWAY);
    }
    let mut builder = Response::builder()
        .status(status)
        .header("Access-Control-Allow-Origin", "*");
    if let Some(content_type) = content_type {
        builder = builder.header("Content-Type", content_type);
    }
    builder.body(bytes).unwrap_or_default()
}

fn handle_protocol(app: &AppHandle, request: &Request<Vec<u8>>) -> Response<Vec<u8>> {
    if !is_api_path(request.uri().path()) {
        return simple_response(StatusCode::NOT_FOUND);
    }
    if request.method() == "OPTIONS" {
        return Response::builder()
            .status(StatusCode::NO_CONTENT)
            .header("Access-Control-Allow-Origin", "*")
            .header(
                "Access-Control-Allow-Methods",
                "GET, POST, PUT, PATCH, DELETE, OPTIONS",
            )
            .header("Access-Control-Allow-Headers", "*")
            .body(Vec::new())
            .unwrap_or_default();
    }
    let (port, token) = {
        let state = app.state::<Mutex<Backend>>();
        let backend = state.lock().unwrap_or_else(|e| e.into_inner());
        if backend.child.is_none() {
            return simple_response(StatusCode::SERVICE_UNAVAILABLE);
        }
        (backend.port, backend.token.clone())
    };
    proxy(port, &token, request)
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Mutex::new(Backend::default()))
        .register_asynchronous_uri_scheme_protocol("wikify", |ctx, request, responder| {
            let app = ctx.app_handle().clone();
            thread::spawn(move || responder.respond(handle_protocol(&app, &request)));
        })
        .setup(|app| {
            WebviewWindowBuilder::from_config(app, &app.config().app.windows[0])?
                .on_navigation(|url| !open_external(url))
                .on_new_window(|url, _| {
                    open_external(&url);
                    NewWindowResponse::Deny
                })
                .build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            start_backend,
            get_settings,
            save_settings,
            save_notion_token,
            pick_local_folder,
            pick_topic_folder,
            export_wiki,
            get_logs,
            open_log_dir
        ])
        .build(tauri::generate_context!())
        .expect("failed to build Wikify app");
    app.run(|app, event| {
        if let RunEvent::Exit = event {
            stop_backend(app);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_outside_pages_leave_the_app_window() {
        let external = |url: &str| is_external(&url.parse().unwrap());
        assert!(external("https://example.com/a?b=1&c=2"));
        assert!(external("http://tauri.localhost.example.com/"));
        for app in [
            "tauri://localhost/wiki/rag",
            "http://tauri.localhost/wiki/rag",
            "http://localhost:5173/",
            "wikify://localhost/api/health/",
            "about:blank",
        ] {
            assert!(!external(app), "{app}");
        }
    }

    #[test]
    fn settings_diff_and_collision() {
        // 예전 settings.json({})을 읽어도 자동 실행이 켜져 있어야 한다.
        let mut prefs = normalize(serde_json::from_str("{}").unwrap()).unwrap();
        assert!(prefs.auto_dreaming && prefs.dreaming_time == "02:00");
        for bad in ["24:00", "12:60", "2:00", "+2:00", "02:00:00"] {
            let prefs = serde_json::from_value(serde_json::json!({"dreaming_time":bad})).unwrap();
            assert!(normalize(prefs).is_err(), "{bad}");
        }
        assert_eq!(diff(&prefs), serde_json::json!({}));
        prefs.shortcuts.insert("search".into(), "Mod+J".into());
        assert_eq!(
            diff(&prefs),
            serde_json::json!({"shortcuts":{"search":"Mod+J"}})
        );
        prefs.shortcuts.insert("edit".into(), "Mod+J".into());
        assert!(normalize(prefs).is_err());
    }

    #[test]
    fn keychain_entry_keeps_both_keys_apart_from_settings() {
        let read = |json: &str| serde_json::from_str::<Keys>(json).unwrap();
        let pair = |keys: &Keys| (keys.llm_api_key.clone(), keys.notion_api_key.clone());
        // Notion 토큰이 없던 항목도 읽고, 예전 혼합 항목으로 보지 않는다.
        let old = read(r#"{"llm_api_key":"L"}"#);
        assert!(pair(&old) == ("L".into(), "".into()) && old.legacy.is_empty());
        // 혼합 항목은 키를 뺀 나머지가 일반 설정이 되고, 다시 쓸 때 빠진다.
        let mixed = read(r#"{"llm_api_key":"L","notion_api_key":"N","local_folder":"/notes"}"#);
        let entry = serde_json::to_value(&mixed).unwrap();
        assert_eq!(
            entry,
            serde_json::json!({"llm_api_key":"L","notion_api_key":"N"})
        );
        let prefs: Preferences = serde_json::from_value(mixed.legacy.clone().into()).unwrap();
        assert!(prefs.local_folder == "/notes" && prefs.auto_dreaming);
        // LLM 키를 바꿔도 Notion 토큰이 남는다. 빈 키는 아무것도 바꾸지 않고, clear만 둘 다 지운다.
        let changed = |llm: &str, clear| {
            changed_keys(mixed.clone(), llm.into(), clear).map(|keys| pair(&keys))
        };
        assert_eq!(changed("L2", false), Some(("L2".into(), "N".into())));
        assert_eq!(changed("", false), None);
        assert_eq!(changed("L2", true), Some(("".into(), "".into())));
        // 토큰을 바꾸거나 지워도 LLM 키가 남는다.
        for (token, saved) in [(" N2 ", "N2"), ("", "")] {
            let keys = with_notion_token(mixed.clone(), token);
            assert_eq!(pair(&keys), ("L".into(), saved.into()));
        }
        assert!(serde_json::from_str::<Keys>(r#"{"notion_api_key":"N"}"#).is_err());
    }

    #[test]
    fn settings_ipc_keeps_secrets_out_of_json() {
        let input: SettingsInput = serde_json::from_value(serde_json::json!({
           "llm_api_key":"test-only","clear_key":false,"reset_data":false,"theme":"dark","llm_model":"test",
           "local_folder":"","embedding_backend":"api",
           "shortcuts":{"search":"Mod+K","edit":"Mod+E","settings":"Mod+,"}
        }))
        .unwrap();
        let prefs = normalize(input.prefs).unwrap();
        let dir = std::env::temp_dir().join(random_hex(16));
        fs::create_dir(&dir).unwrap();
        write_preferences(&dir, &prefs).unwrap();
        let path = dir.join("settings.json");
        let json: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(json, serde_json::json!({"theme":"dark","llm_model":"test"}));
        write_preferences(&dir, &defaults()).unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), "{}");
        fs::remove_file(path).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn reset_data_removes_only_app_stores() {
        let dir = std::env::temp_dir().join(random_hex(16));
        fs::create_dir_all(dir.join("media/notion_images")).unwrap();
        fs::create_dir(dir.join("models")).unwrap();
        fs::create_dir(dir.join("topics")).unwrap();
        for name in [
            "wikify.sqlite3",
            "wikify.sqlite3-wal",
            "wikify.sqlite3-shm",
            "search.sqlite3",
            "media/notion_images/a.png",
            "topics/article.md",
            "models/model.onnx",
            "settings.json",
            "note.md",
        ] {
            fs::write(dir.join(name), "x").unwrap();
        }
        reset_data(&dir).unwrap();
        // 이미 비어 있어도 실패하지 않는다.
        reset_data(&dir).unwrap();
        let mut left: Vec<_> = fs::read_dir(&dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().into_string().unwrap())
            .collect();
        left.sort();
        assert_eq!(left, ["models", "note.md", "settings.json"]);
        assert!(dir.join("models/model.onnx").exists());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn folders_inside_app_data_are_refused() {
        let data = Path::new("/Users/me/Wikify");
        for inside in ["", "topics", "topics/mine", "media/mine"] {
            assert!(picked_folder(data, &data.join(inside)).is_err(), "{inside}");
        }
        assert!(picked_folder(data, Path::new("/Users/me/Wikify-notes")).is_ok());
    }

    #[test]
    fn parse_env_skips_comments_and_keeps_equals_in_value() {
        let text = "# comment\n\nA=1\n  B = x=y \nLLM_MODEL=\nnoequals\n";
        assert_eq!(
            parse_env(text),
            vec![
                ("A".to_string(), "1".to_string()),
                ("B".to_string(), " x=y".to_string()),
                ("LLM_MODEL".to_string(), String::new()),
            ]
        );
    }

    #[test]
    fn desktop_search_env_matches_env_example_defaults() {
        let defaults = parse_env(include_str!("../../.env.example"));
        for (key, value) in DESKTOP_SEARCH_ENV {
            assert!(
                defaults.contains(&(key.to_string(), value.to_string())),
                "{key}={value} differs from .env.example"
            );
        }
    }

    #[test]
    fn only_api_paths_are_proxied() {
        assert!(is_api_path("/api/health/"));
        assert!(!is_api_path("/api"));
        assert!(!is_api_path("/admin/"));
        assert!(!is_api_path("/"));
    }

    #[test]
    fn embedding_backend_must_be_api_or_local() {
        assert!(validate_backend("api").is_ok());
        assert!(validate_backend("local").is_ok());
        assert!(validate_backend("").is_err());
        assert!(validate_backend("LOCAL").is_err());
    }

    #[test]
    fn local_source_roots_rejects_commas() {
        assert_eq!(local_source_roots("").unwrap(), "");
        assert_eq!(
            local_source_roots("/Users/me/notes").unwrap(),
            "desktop=/Users/me/notes"
        );
        assert!(local_source_roots("/Users/me/a,b").is_err());
    }
}
