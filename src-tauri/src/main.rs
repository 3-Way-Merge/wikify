#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs::{self, File};
use std::io::Read;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::http::{Request, Response, StatusCode};
use tauri::{AppHandle, Manager, RunEvent};
use tauri_plugin_dialog::DialogExt;

const TOKEN_HEADER: &str = "X-Wikify-Local-Token";
const KEYRING_SERVICE: &str = "Wikify";
const KEYRING_USER: &str = "settings";

#[derive(Default)]
struct Backend {
    child: Option<Child>,
    port: u16,
    token: String,
}

#[derive(Serialize, Deserialize, Default)]
struct StoredSettings {
    #[serde(default)]
    llm_api_key: String,
    #[serde(default)]
    llm_model: String,
    #[serde(default)]
    embedding_backend: String,
    #[serde(default)]
    local_folder: String,
}

#[derive(Serialize)]
struct PublicSettings {
    has_llm_api_key: bool,
    llm_model: String,
    embedding_backend: String,
    local_folder: String,
}

#[derive(Deserialize)]
struct SettingsInput {
    llm_api_key: String,
    llm_model: String,
    embedding_backend: String,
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

fn load_settings() -> Result<StoredSettings, String> {
    match keyring_entry()?.get_password() {
        Ok(json) => Ok(serde_json::from_str(&json).unwrap_or_default()),
        Err(keyring::Error::NoEntry) => Ok(StoredSettings::default()),
        Err(_) => Err("KEYCHAIN_FAILED".into()),
    }
}

fn store_settings(settings: &StoredSettings) -> Result<(), String> {
    let json = serde_json::to_string(settings).map_err(|_| "KEYCHAIN_FAILED".to_string())?;
    keyring_entry()?
        .set_password(&json)
        .map_err(|_| "KEYCHAIN_FAILED".into())
}

fn embedding_backend(settings: &StoredSettings) -> &str {
    if settings.embedding_backend.is_empty() {
        "api"
    } else {
        &settings.embedding_backend
    }
}

// Windows에서 GUI 앱이 콘솔 프로그램을 띄우면 빈 터미널 창이 함께 열리고, 사용자가 그 창을 닫으면 sidecar가 죽는다.
fn hidden_command(program: impl AsRef<std::ffi::OsStr>) -> Command {
    #[cfg_attr(not(windows), allow(unused_mut))]
    let mut cmd = Command::new(program);
    #[cfg(windows)]
    std::os::windows::process::CommandExt::creation_flags(&mut cmd, 0x0800_0000); // CREATE_NO_WINDOW
    cmd
}

// Finder로 연 macOS 앱은 셸 PATH를 물려받지 않아 Homebrew/Docker Desktop 경로를 앞에 붙인다.
fn docker() -> Command {
    let mut cmd = hidden_command("docker");
    if cfg!(unix) {
        let path = std::env::var("PATH").unwrap_or_default();
        cmd.env("PATH", format!("/usr/local/bin:/opt/homebrew/bin:{path}"));
    }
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

fn log_handles(log: &File) -> Result<(Stdio, Stdio), String> {
    let out = log.try_clone().map_err(|_| "SIDECAR_FAILED".to_string())?;
    let err = log.try_clone().map_err(|_| "SIDECAR_FAILED".to_string())?;
    Ok((out.into(), err.into()))
}

fn sidecar_command(
    exe: &Path,
    env: &[(String, String)],
    data_dir: &Path,
    log: &File,
) -> Result<Command, String> {
    let (out, err) = log_handles(log)?;
    let mut cmd = hidden_command(exe);
    cmd.envs(env.iter().map(|(k, v)| (k, v)))
        .current_dir(data_dir)
        .stdin(Stdio::null())
        .stdout(out)
        .stderr(err);
    Ok(cmd)
}

fn start_backend_blocking(app: &AppHandle) -> Result<(), String> {
    stop_backend(app);

    match docker()
        .args(["info"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
    {
        Err(_) => return Err("DOCKER_MISSING".into()),
        Ok(status) if !status.success() => return Err("DOCKER_STOPPED".into()),
        Ok(_) => {}
    }

    let resource_dir = app
        .path()
        .resource_dir()
        .map_err(|_| "SIDECAR_FAILED".to_string())?;
    let compose = resource_dir.join("infra").join("docker-compose.yml");
    // -p infra: 개발용 compose와 같은 프로젝트·볼륨을 쓰고, --no-recreate: 떠 있는 개발 컨테이너를 다시 만들지 않는다.
    let infra_ok = docker()
        .args(["compose", "-p", "infra", "-f"])
        .arg(&compose)
        .args(["up", "-d", "--wait", "--no-recreate"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !infra_ok {
        return Err("INFRA_FAILED".into());
    }

    // backend/search_rag/local_embedding.py의 model_dir() 기준 폴더와 같아야 로컬 임베딩 모델을 공유한다.
    let data_dir: PathBuf = app
        .path()
        .local_data_dir()
        .map_err(|_| "SIDECAR_FAILED".to_string())?
        .join(if cfg!(target_os = "linux") {
            "wikify"
        } else {
            "Wikify"
        });
    fs::create_dir_all(&data_dir).map_err(|_| "SIDECAR_FAILED".to_string())?;
    let log =
        File::create(data_dir.join("sidecar.log")).map_err(|_| "SIDECAR_FAILED".to_string())?;

    let settings = load_settings().map_err(|_| "SIDECAR_FAILED".to_string())?;
    let token = random_hex(32);
    let backend = embedding_backend(&settings).to_string();
    let mut env =
        parse_env(&fs::read_to_string(resource_dir.join(".env.example")).unwrap_or_default());
    env.extend([
        ("DJANGO_DEBUG".into(), "false".into()),
        ("DJANGO_SECRET_KEY".into(), random_hex(32)),
        ("INTERNAL_API_TOKEN".into(), random_hex(32)),
        ("WIKIFY_LOCAL_TOKEN".into(), token.clone()),
        ("DEV_BYPASS_AUTH".into(), "true".into()),
        ("LLM_API_KEY".into(), settings.llm_api_key.clone()),
        ("LLM_MODEL".into(), settings.llm_model.clone()),
        ("EMBEDDING_BACKEND".into(), backend.clone()),
        (
            "LOCAL_MEDIA_ROOT".into(),
            data_dir.join("media").to_string_lossy().into_owned(),
        ),
        (
            "LOCAL_SOURCE_ROOTS".into(),
            local_source_roots(&settings.local_folder).unwrap_or_default(),
        ),
    ]);
    if backend == "local" {
        // 로컬 Qwen3 임베딩 cosine 분포 보정값 (docs/VERIFICATION_REPORT.md §3.3).
        env.push(("RAG_SCORE_THRESHOLD_VECTOR".into(), "0.735".into()));
    }

    let exe = resource_dir
        .join("wikify-backend")
        .join(format!("wikify-backend{}", std::env::consts::EXE_SUFFIX));
    let migrated = sidecar_command(&exe, &env, &data_dir, &log)?
        .args(["migrate", "--noinput"])
        .status()
        .map(|s| s.success())
        .unwrap_or(false);
    if !migrated {
        return Err("SIDECAR_FAILED".into());
    }
    if backend == "local" {
        // 모델은 번들이 아니라 data_dir/models에 받으며, 실패해도 기동은 계속한다(원인은 sidecar.log).
        let _ = sidecar_command(&exe, &env, &data_dir, &log)?
            .arg("download_embedding_model")
            .status();
    }

    let port = TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map_err(|_| "SIDECAR_FAILED".to_string())?
        .port();
    let mut cmd = sidecar_command(&exe, &env, &data_dir, &log)?;
    // stdin 쓰기 끝을 Child에 묶어 두면 셸이 비정상 종료될 때 EOF를 받은 sidecar가 스스로 종료한다(Windows는 셸 프로세스를 기다린다).
    cmd.args(["runserver", "--noreload", &format!("127.0.0.1:{port}")])
        .stdin(Stdio::piped());
    #[cfg(unix)]
    std::os::unix::process::CommandExt::process_group(&mut cmd, 0);
    let mut child = cmd.spawn().map_err(|_| "SIDECAR_FAILED".to_string())?;

    let agent = ureq::AgentBuilder::new()
        .timeout(Duration::from_secs(2))
        .build();
    let url = format!("http://127.0.0.1:{port}/api/health/");
    let deadline = Instant::now() + Duration::from_secs(60);
    loop {
        if !matches!(child.try_wait(), Ok(None)) || Instant::now() >= deadline {
            kill_tree(&mut child);
            return Err("SIDECAR_FAILED".into());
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
fn get_settings() -> Result<PublicSettings, String> {
    let settings = load_settings()?;
    Ok(PublicSettings {
        has_llm_api_key: !settings.llm_api_key.is_empty(),
        llm_model: settings.llm_model.clone(),
        embedding_backend: embedding_backend(&settings).to_string(),
        local_folder: settings.local_folder,
    })
}

#[tauri::command]
fn save_settings(settings: SettingsInput) -> Result<(), String> {
    validate_backend(&settings.embedding_backend)?;
    let mut stored = load_settings()?;
    if !settings.llm_api_key.is_empty() {
        stored.llm_api_key = settings.llm_api_key;
    }
    stored.llm_model = settings.llm_model;
    stored.embedding_backend = settings.embedding_backend;
    store_settings(&stored)
}

#[tauri::command]
async fn pick_local_folder(app: AppHandle) -> Result<Option<String>, String> {
    // blocking 다이얼로그는 메인 스레드에서 부르면 교착되므로 별도 스레드에서 연다.
    let picked =
        tauri::async_runtime::spawn_blocking(move || app.dialog().file().blocking_pick_folder())
            .await
            .map_err(|_| "DIALOG_FAILED".to_string())?;
    let Some(picked) = picked else {
        return Ok(None);
    };
    let folder = picked
        .into_path()
        .map_err(|_| "INVALID_FOLDER".to_string())?
        .to_string_lossy()
        .into_owned();
    local_source_roots(&folder)?;
    let mut stored = load_settings()?;
    stored.local_folder = folder.clone();
    store_settings(&stored)?;
    Ok(Some(folder))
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
        .invoke_handler(tauri::generate_handler![
            start_backend,
            get_settings,
            save_settings,
            pick_local_folder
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
