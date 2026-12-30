//! Speech recognition that runs entirely on this PC.
//!
//! Audio is held in memory between Start and Stop, turned into text, then
//! dropped. It is never written to disk or sent anywhere.

use std::path::{Path, PathBuf};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, LazyLock, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{FromSample, SampleFormat, SizedSample};
use regex::Regex;
use serde::Serialize;
use ts_rs::TS;
use whisper_rs::{FullParams, SamplingStrategy, WhisperContext, WhisperContextParameters};

use crate::engine::{Error, Result};

const SAMPLE_RATE: usize = 16_000;
const MAX_SECONDS: usize = 120;
/// The page asks for the level while it is open; without that, stop listening.
const ABANDONED: Duration = Duration::from_secs(15);

static NOTES: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*").unwrap());

const NO_MICROPHONE: &str = "Your microphone could not be opened. Check that one is connected and that \
    Windows Settings > Privacy & security > Microphone allows desktop apps.";

#[derive(Clone, Debug, Default, PartialEq, Serialize, TS)]
#[ts(export)]
pub struct Listening {
    pub listening: bool,
    pub seconds: f32,
    /// Loudness from 0 to 1.
    pub level: f32,
}

#[derive(Default)]
struct Heard {
    /// Mono sound at the microphone's own rate.
    samples: Vec<f32>,
    rate: usize,
    level: f32,
}

struct Recording {
    heard: Arc<Mutex<Heard>>,
    last_seen: Arc<Mutex<Instant>>,
    /// Dropping this closes the microphone.
    stop: Sender<()>,
}

pub struct Speech {
    model: Option<PathBuf>,
    context: Mutex<Option<WhisperContext>>,
    recording: Mutex<Option<Recording>>,
}

fn lock<T>(value: &Mutex<T>) -> MutexGuard<'_, T> {
    value.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Average neighbouring samples down to 16 kHz, which also softens aliasing.
fn resample(samples: &[f32], rate: usize) -> Vec<f32> {
    if rate == SAMPLE_RATE || rate == 0 {
        return samples.to_vec();
    }
    let step = rate as f64 / SAMPLE_RATE as f64;
    (0..(samples.len() as f64 / step) as usize)
        .map(|index| {
            let from = (index as f64 * step) as usize;
            let to = (((index + 1) as f64 * step) as usize).clamp(from + 1, samples.len().max(from + 1));
            let part = &samples[from.min(samples.len())..to.min(samples.len())];
            part.iter().sum::<f32>() / part.len().max(1) as f32
        })
        .collect()
}

/// Join the pieces and drop notes such as [BLANK_AUDIO] or (typing).
fn tidy(text: &str) -> String {
    let text = NOTES.replace_all(text, " ").split_whitespace().collect::<Vec<_>>().join(" ");
    if text.chars().any(char::is_alphanumeric) { text } else { String::new() }
}

fn open<T>(
    device: &cpal::Device,
    config: cpal::StreamConfig,
    heard: Arc<Mutex<Heard>>,
) -> std::result::Result<cpal::Stream, cpal::Error>
where
    T: SizedSample,
    f32: FromSample<T>,
{
    let channels = usize::from(config.channels).max(1);
    device.build_input_stream(
        config,
        move |data: &[T], _: &_| {
            let mut heard = lock(&heard);
            if heard.samples.len() >= MAX_SECONDS * heard.rate {
                return;
            }
            let before = heard.samples.len();
            heard.samples.extend(
                data.chunks_exact(channels)
                    .map(|frame| frame.iter().map(|sample| f32::from_sample_(*sample)).sum::<f32>() / channels as f32),
            );
            let block = &heard.samples[before..];
            let power = block.iter().map(|sample| sample * sample).sum::<f32>() / block.len().max(1) as f32;
            heard.level = (power.sqrt() * 6.0).sqrt().min(1.0);
        },
        |error| tracing::warn!("The microphone reported a problem: {:?}", error.kind()),
        None,
    )
}

/// Own the microphone on one thread until told to stop.
fn listen(heard: Arc<Mutex<Heard>>, last_seen: Arc<Mutex<Instant>>, ready: Sender<bool>, stop: Receiver<()>) {
    let start = || -> Option<cpal::Stream> {
        let device = cpal::default_host().default_input_device()?;
        let supported = device.default_input_config().ok()?;
        let format = supported.sample_format();
        let config: cpal::StreamConfig = supported.into();
        lock(&heard).rate = config.sample_rate as usize;
        let stream = match format {
            SampleFormat::F32 => open::<f32>(&device, config, heard.clone()),
            SampleFormat::I16 => open::<i16>(&device, config, heard.clone()),
            SampleFormat::I32 => open::<i32>(&device, config, heard.clone()),
            _ => return None,
        };
        let stream = stream.inspect_err(|cause| tracing::warn!("The microphone could not be opened: {cause}")).ok()?;
        stream.play().ok()?;
        Some(stream)
    };
    let stream = start();
    let _ = ready.send(stream.is_some());
    if stream.is_some() {
        while let Err(std::sync::mpsc::RecvTimeoutError::Timeout) = stop.recv_timeout(Duration::from_secs(1)) {
            if lock(&last_seen).elapsed() > ABANDONED {
                lock(&heard).samples = Vec::new();
                break;
            }
        }
    }
}

impl Speech {
    pub fn new(model: Option<PathBuf>) -> Self {
        Speech { model, context: Mutex::default(), recording: Mutex::default() }
    }

    pub fn available(&self) -> bool {
        self.model.is_some()
    }

    pub fn start(&self) -> Result<()> {
        if !self.available() {
            return Err(Error::text("The speech model is missing. Reinstall FocusAI to use voice check-ins."));
        }
        let mut recording = lock(&self.recording);
        *recording = None;
        let heard = Arc::new(Mutex::new(Heard::default()));
        let last_seen = Arc::new(Mutex::new(Instant::now()));
        let (ready, opened) = channel();
        let (stop, stopped) = channel();
        let (sound, seen) = (heard.clone(), last_seen.clone());
        std::thread::spawn(move || listen(sound, seen, ready, stopped));
        if !opened.recv().unwrap_or(false) {
            return Err(Error::text(NO_MICROPHONE));
        }
        *recording = Some(Recording { heard, last_seen, stop });
        Ok(())
    }

    pub fn status(&self) -> Listening {
        let recording = lock(&self.recording);
        let Some(recording) = recording.as_ref() else { return Listening::default() };
        *lock(&recording.last_seen) = Instant::now();
        let heard = lock(&recording.heard);
        Listening {
            listening: true,
            seconds: heard.samples.len() as f32 / heard.rate.max(1) as f32,
            level: heard.level,
        }
    }

    pub fn cancel(&self) {
        *lock(&self.recording) = None;
    }

    /// Stop listening and turn what was heard into text.
    pub fn stop(&self) -> Result<String> {
        let recording = lock(&self.recording)
            .take()
            .ok_or_else(|| Error::text("Nothing was being recorded. Press Start and try again."))?;
        drop(recording.stop);
        let heard = std::mem::take(&mut *lock(&recording.heard));
        let audio = resample(&heard.samples, heard.rate);
        if audio.len() < SAMPLE_RATE * 2 / 5 {
            return Err(Error::text("That was too short to hear. Press Start, speak, then press Stop."));
        }
        if audio.iter().all(|sample| *sample == 0.0) {
            return Err(Error::text(
                "Your microphone sent only silence. Check that it isn't muted and that Windows Settings > \
                 Privacy & security > Microphone allows desktop apps.",
            ));
        }
        let text = self.transcribe(&audio)?;
        if text.is_empty() {
            return Err(Error::text("No words were heard. Move closer to the microphone and try again."));
        }
        Ok(text)
    }

    fn transcribe(&self, audio: &[f32]) -> Result<String> {
        let mut context = lock(&self.context);
        let mut run = || -> std::result::Result<String, whisper_rs::WhisperError> {
            if context.is_none() {
                let path = self.model.as_deref().unwrap_or(Path::new(""));
                *context = Some(WhisperContext::new_with_params(path, WhisperContextParameters::default())?);
            }
            let mut state = context.as_ref().ok_or(whisper_rs::WhisperError::InitError)?.create_state()?;
            let mut params = FullParams::new(SamplingStrategy::Greedy { best_of: 1 });
            let threads = std::thread::available_parallelism().map_or(4, |count| count.get());
            params.set_n_threads(threads.saturating_sub(2).clamp(2, 6) as i32);
            params.set_language(Some("en"));
            params.set_print_progress(false);
            params.set_print_realtime(false);
            params.set_print_special(false);
            params.set_print_timestamps(false);
            // Whisper reads 30 seconds (1500 steps) at a time; short speech
            // needs far less.
            params.set_audio_ctx((audio.len() / SAMPLE_RATE * 50 + 128).clamp(768, 1500) as i32);
            state.full(params, audio)?;
            Ok(state
                .as_iter()
                .filter_map(|part| part.to_str_lossy().ok().map(|text| text.into_owned()))
                .collect::<Vec<_>>()
                .join(" "))
        };
        run().map(|text| tidy(&text)).map_err(|cause| {
            tracing::warn!("Speech could not be recognised: {cause}");
            Error::text("Your speech could not be turned into text. Please try again.")
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sound_is_resampled_to_the_right_length() {
        let second: Vec<f32> =
            (0..48_000).map(|n| (n as f32 * 440.0 * std::f32::consts::TAU / 48_000.0).sin()).collect();
        let result = resample(&second, 48_000);
        assert_eq!(result.len(), SAMPLE_RATE);
        let crossings = result.windows(2).filter(|pair| pair[0] <= 0.0 && pair[1] > 0.0).count();
        assert!((438..=441).contains(&crossings), "still 440 Hz, got {crossings}");
        assert_eq!(resample(&second[..8000], 8000).len(), SAMPLE_RATE);
        assert!(resample(&[], 44_100).is_empty());
    }

    #[test]
    fn notes_are_not_words() {
        assert_eq!(tidy(" [BLANK_AUDIO] (typing) *coughs* "), "");
        assert_eq!(tidy(" Hello  [noise] there. "), "Hello there.");
        assert_eq!(tidy(" ... "), "");
    }

    /// Run with a WAV path in FOCUSAI_TEST_WAV and the model in FOCUSAI_SPEECH_MODEL.
    #[test]
    #[ignore = "needs the speech model and a recording"]
    fn a_recording_becomes_text() {
        let model = std::env::var_os("FOCUSAI_SPEECH_MODEL").map(PathBuf::from);
        let bytes = std::fs::read(std::env::var("FOCUSAI_TEST_WAV").unwrap()).unwrap();
        let audio: Vec<f32> =
            bytes[44..].as_chunks().0.iter().map(|b| f32::from(i16::from_le_bytes(*b)) / 32768.0).collect();
        let started = Instant::now();
        let text = Speech::new(model).transcribe(&audio).unwrap();
        println!("{:.1}s of speech in {:.1?}: {text}", audio.len() as f32 / 16_000.0, started.elapsed());
        assert!(!text.is_empty());
    }
}
