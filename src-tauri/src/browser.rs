//! The optional Chrome extension reports the domain of the active tab here.
//!
//! Only the domain is accepted, it lives in memory for 75 seconds, and it is
//! never saved. The service listens on this PC's own address only.

use std::net::{Ipv4Addr, SocketAddr};
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use axum::extract::{Request, State as Shared};
use axum::http::{HeaderMap, StatusCode, header};
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::{Json, Router};
use regex::Regex;
use serde_json::{Value, json};
use subtle::ConstantTimeEq;

use crate::classify::State;
use crate::engine::Engine;
use crate::secret;

pub const PORT: u16 = 5000;
const CONTEXT_TTL: Duration = Duration::from_secs(75);
const REVISION_TTL: Duration = Duration::from_secs(10);

static EXTENSION: LazyLock<Regex> = LazyLock::new(|| Regex::new("^chrome-extension://[a-p]{32}$").unwrap());
static DOMAIN: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^https?://(?:www\.)?((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)$",
    )
    .unwrap()
});

const FOCUSED: &[&str] = &[
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "stackoverflow.com",
    "leetcode.com",
    "hackerrank.com",
    "geeksforgeeks.org",
    "coursera.org",
    "udemy.com",
    "khanacademy.org",
    "edx.org",
    "notion.so",
    "docs.google.com",
    "drive.google.com",
];
const DISTRACTED: &[&str] =
    &["instagram.com", "reddit.com", "facebook.com", "x.com", "tiktok.com", "steampowered.com", "roblox.com"];

fn domain_state(domain: &str) -> Option<State> {
    let within = |sites: &[&str]| {
        sites.iter().any(|site| domain.strip_suffix(site).is_some_and(|rest| rest.is_empty() || rest.ends_with('.')))
    };
    if within(FOCUSED) {
        Some(State::Focused)
    } else if within(DISTRACTED) {
        Some(State::Distracted)
    } else {
        None
    }
}

struct Context {
    state: Option<State>,
    expires: Instant,
}

struct Inner {
    context: Option<Context>,
    origin: Option<String>,
    token: String,
    latest: i64,
    /// The update that may still be applied. A later clear cancels it.
    pending: Option<(i64, Instant)>,
}

pub struct BrowserContext(Mutex<Inner>);

impl Default for BrowserContext {
    fn default() -> Self {
        BrowserContext(Mutex::new(Inner { context: None, origin: None, token: secret(), latest: 0, pending: None }))
    }
}

impl BrowserContext {
    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn available(&self) -> bool {
        self.inner().context.as_ref().is_some_and(|context| Instant::now() < context.expires)
    }

    pub fn state(&self) -> Option<State> {
        self.inner().context.as_ref().filter(|context| Instant::now() < context.expires)?.state
    }

    pub fn clear(&self) {
        let mut inner = self.inner();
        inner.latest += 1;
        inner.context = None;
        inner.pending = None;
    }

    fn pair(&self, origin: &str) -> Option<String> {
        let mut inner = self.inner();
        if inner.origin.get_or_insert_with(|| origin.to_string()) != origin {
            return None;
        }
        Some(inner.token.clone())
    }

    fn authorized(&self, headers: &HeaderMap) -> bool {
        let inner = self.inner();
        let origin = headers.get(header::ORIGIN).and_then(|value| value.to_str().ok());
        origin.is_some()
            && origin == inner.origin.as_deref()
            && bool::from(bearer(headers).as_bytes().ct_eq(inner.token.as_bytes()))
    }

    fn revise(&self) -> i64 {
        let mut inner = self.inner();
        inner.latest += 1;
        inner.pending = Some((inner.latest, Instant::now() + REVISION_TTL));
        inner.latest
    }

    fn update(&self, domain: &str, revision: i64) -> bool {
        let mut inner = self.inner();
        let current = inner.pending.take_if(|(id, until)| *id == revision && Instant::now() <= *until);
        if current.is_some() {
            inner.context = Some(Context { state: domain_state(domain), expires: Instant::now() + CONTEXT_TTL });
        }
        current.is_some()
    }
}

pub fn bearer(headers: &HeaderMap) -> &str {
    headers
        .get(header::AUTHORIZATION)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.strip_prefix("Bearer "))
        .unwrap_or("")
}

fn refuse(status: StatusCode, message: &str) -> Response {
    (status, Json(json!({ "accepted": false, "error": message }))).into_response()
}

/// Only the extension may call this. Checking the host as well stops a website
/// from reaching it by pointing its own name at this PC.
/// Why a request is turned away, if it is.
fn refusal(headers: &HeaderMap) -> Option<&'static str> {
    let read = |name| headers.get(name).and_then(|value| value.to_str().ok());
    let local = [format!("127.0.0.1:{PORT}"), format!("localhost:{PORT}")];
    if !read(header::HOST).is_some_and(|host| local.contains(&host.to_lowercase())) {
        return Some("FocusAI accepts requests only on its local address.");
    }
    if read(header::ORIGIN).is_some_and(|origin| !EXTENSION.is_match(origin)) {
        return Some("This browser origin is not allowed.");
    }
    None
}

async fn protect(request: Request, next: Next) -> Response {
    match refusal(request.headers()) {
        Some(reason) => refuse(StatusCode::FORBIDDEN, reason),
        None => next.run(request).await,
    }
}

type App = Shared<Arc<Engine>>;

async fn pair(Shared(engine): App, headers: HeaderMap, Json(_): Json<Value>) -> Response {
    let origin = headers.get(header::ORIGIN).and_then(|value| value.to_str().ok()).unwrap_or("");
    match engine.browser.pair(origin).filter(|_| !origin.is_empty()) {
        Some(token) => Json(json!({ "paired": true, "pairing_token": token })).into_response(),
        None => refuse(StatusCode::FORBIDDEN, "Local extension pairing was rejected."),
    }
}

async fn status(Shared(engine): App) -> Json<Value> {
    Json(json!({ "backend": "connected", "context_available": engine.browser.available() }))
}

async fn revision(Shared(engine): App, headers: HeaderMap, Json(body): Json<Value>) -> Response {
    if !engine.browser.authorized(&headers) {
        return refuse(StatusCode::UNAUTHORIZED, "Local extension authorization failed.");
    }
    match body["action"].as_str() {
        Some("update") => Json(json!({ "accepted": true, "revision": engine.browser.revise() })).into_response(),
        Some("clear") => {
            engine.browser.clear();
            Json(json!({ "accepted": true, "available": false })).into_response()
        }
        _ => refuse(StatusCode::BAD_REQUEST, "Invalid browser context action."),
    }
}

async fn update(Shared(engine): App, headers: HeaderMap, Json(body): Json<Value>) -> Response {
    if !engine.browser.authorized(&headers) {
        return refuse(StatusCode::UNAUTHORIZED, "Local extension authorization failed.");
    }
    if body["enabled"] == json!(false) {
        engine.browser.clear();
        return Json(json!({ "accepted": true, "available": false })).into_response();
    }
    let url = body["url"].as_str().map(str::to_lowercase).unwrap_or_default();
    let domain = DOMAIN.captures(&url).and_then(|found| found.get(1)).filter(|domain| domain.len() <= 253);
    match (domain, body["revision"].as_i64()) {
        (Some(domain), Some(revision)) if body["browser"] == json!("chrome") => {
            if engine.browser.update(domain.as_str(), revision) {
                Json(json!({ "accepted": true, "available": true })).into_response()
            } else {
                refuse(StatusCode::CONFLICT, "Stale browser context update.")
            }
        }
        _ => refuse(StatusCode::BAD_REQUEST, "Invalid browser context request."),
    }
}

pub fn router(engine: Arc<Engine>) -> Router {
    Router::new()
        .route("/api/browser-context", get(status).post(update))
        .route("/api/browser-context/pair", post(pair))
        .route("/api/browser-context/revision", post(revision))
        .layer(middleware::from_fn(protect))
        .with_state(engine)
}

pub async fn serve(engine: Arc<Engine>) {
    // The extension is optional, so a busy port must not stop the app.
    match tokio::net::TcpListener::bind(SocketAddr::from((Ipv4Addr::LOCALHOST, PORT))).await {
        Ok(listener) => {
            if let Err(cause) = axum::serve(listener, router(engine)).await {
                tracing::warn!("The browser extension service stopped: {cause}");
            }
        }
        Err(cause) => tracing::warn!("The browser extension cannot connect because port {PORT} is busy: {cause}"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn domains_are_judged_by_their_registered_name() {
        assert_eq!(domain_state("gist.github.com"), Some(State::Focused));
        assert_eq!(domain_state("old.reddit.com"), Some(State::Distracted));
        assert_eq!(domain_state("netflix.com"), None, "x.com must not match inside another name");
        assert_eq!(domain_state("notgithub.com"), None);
    }

    #[test]
    fn a_clear_beats_an_update_already_on_its_way() {
        let context = BrowserContext::default();
        let old = context.revise();
        context.clear();
        assert!(!context.update("github.com", old));
        let new = context.revise();
        assert!(context.update("github.com", new) && context.available());
        assert!(!context.update("reddit.com", new), "each revision works once");
        assert_eq!(context.state(), Some(State::Focused));
    }

    #[test]
    fn addresses_with_paths_or_logins_are_refused() {
        assert_eq!(&DOMAIN.captures("https://www.github.com").unwrap()[1], "github.com");
        for bad in ["https://github.com/private", "https://me:pw@github.com", "file:///c:/x", "https://a b.com"] {
            assert!(!DOMAIN.is_match(bad), "{bad}");
        }
    }

    #[test]
    fn one_extension_pairs_per_run() {
        let context = BrowserContext::default();
        assert!(context.pair("chrome-extension://a").is_some());
        assert!(context.pair("chrome-extension://b").is_none());
    }
}
