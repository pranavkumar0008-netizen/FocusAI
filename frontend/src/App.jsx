import { useEffect, useRef, useState } from "react";
import {
  LayoutDashboard,
  Target,
  BarChart3,
  Brain,
  Settings,
  Monitor,
  Clock3,
  Zap,
  Coffee,
  ChevronRight,
  Activity,
  AlertTriangle,
  TrendingUp,
  Mic,
  MicOff,
  Trash2,
  Download,
} from "lucide-react";

import "./app.css";
import {
  formatDeepFocusMetric,
  getDeepFocusObservationStatus,
  getDeepFocusSummaryMessage,
  getDailyStatsDisplay,
  getBaselineComparisonDisplay,
  getLiveFocusAssessment,
  getPersistedDeepFocusMetrics,
  getPersistedMeasurementUnavailableMessage,
  getSessionActionFailureMessage,
  getSessionElapsedSeconds,
  getSessionRemainingSeconds,
  isExpiredSessionEndResponse,
} from "./focusStatus.js";
import {
  downloadDataExport,
  getExportFilename,
  parseDataExport,
} from "./dataExport.js";
import { fetchDashboardJson } from "./dashboardApi.js";
import {
  DEFAULT_VOICE_LANG,
  getSpeechRecognitionInfo,
  getVoiceErrorMessage,
  resolveSpeechRecognitionConfig,
  shouldFallbackToBrowserRecognition,
} from "./voiceRecognition.js";

const navigationItems = [
  { label: "Dashboard", icon: LayoutDashboard },
  { label: "Focus Sessions", icon: Target },
  { label: "Analytics", icon: BarChart3 },
  { label: "AI Insights", icon: Brain },
  { label: "Voice", icon: Mic },
  { label: "Activity", icon: Monitor },
  { label: "Settings", icon: Settings },
];

function App() {
  const [activePage, setActivePage] = useState("Dashboard");
  const [voiceSupported] = useState(() =>
    Boolean(getSpeechRecognitionInfo())
  );
  const [voiceStatus, setVoiceStatus] = useState(
    voiceSupported ? "idle" : "unsupported"
  );
  const [voiceMode, setVoiceMode] = useState(() => {
    const info = getSpeechRecognitionInfo();
    if (!info) {
      return null;
    }
    return info.supportsLocalProcessing ? "local" : "browser";
  });
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceTranscript, setVoiceTranscript] = useState([]);
  const [voiceInterimTranscript, setVoiceInterimTranscript] = useState("");
  const [voiceError, setVoiceError] = useState("");
  const [voiceAnalysis, setVoiceAnalysis] = useState(null);
  const [voiceAnalysisLoading, setVoiceAnalysisLoading] = useState(false);
  const [voiceAnalysisError, setVoiceAnalysisError] = useState("");
  const voiceRecognitionRef = useRef(null);
  const voiceStopRequestedRef = useRef(false);
  const voiceStartAttemptRef = useRef(0);
  const finalizedVoiceResultsRef = useRef(new Set());
  const voiceAnalysisRequestRef = useRef(0);
  const [activity, setActivity] = useState({
    process: "Loading...",
    title: "Detecting activity...",
    status: "starting",
    updated_at: null,
    focus_state: "neutral",
    focus_score: 0,
    focus_reasons: [],
    idle_seconds: 0,
    keyboard_count: 0,
    mouse_count: 0,
    app_switch_count: 0,
    session_duration: 0,

    distraction_intelligence: {
      level: "none",
      score: 0,
      reasons: [],
    },

    behavior_intelligence: {
      level: "none",
      pattern: "normal",
      confidence: 0,
      signals: 0,
      recent_switches: 0,
      reasons: [],
    },
  });

  const [todayStats, setTodayStats] = useState({
    focus_seconds: 0,
    distraction_seconds: 0,
    distraction_count: 0,
    available: null,
  });

  const [sessionStats, setSessionStats] = useState({
    focus_session_count: 0,
    distraction_session_count: 0,
    neutral_session_count: 0,
    longest_focus_session: null,
    longest_distraction_session: null,
    recent_sessions: [],
  });

  const [baseline, setBaseline] = useState({
    data_available: false,
    activity_records: 0,
    total_sessions: 0,
    focus_session_count: 0,
    distraction_session_count: 0,
    average_focus_session: 0,
    average_distraction_session: 0,
    longest_focus_session: null,
    longest_distraction_session: null,
    total_focus_time: 0,
    total_distraction_time: 0,
    focused_apps: {},
    distracting_apps: {},
    switch_behavior: {},
  });

  const [comparison, setComparison] = useState({
    baseline_available: false,
    current_data_available: false,
    current_data_status: "unavailable",
    focus_session_comparison: "unknown",
    idle_comparison: "unknown",
    switch_comparison: "unknown",
    deviations: [],
    summary: "Not enough personal data yet.",
  });

  const [backendOnline, setBackendOnline] = useState(true);
  const [userSession, setUserSession] = useState(null);
  const [recentUserFocusSessions, setRecentUserFocusSessions] = useState([]);
  const [userFocusSummary, setUserFocusSummary] = useState({
    completed_count: 0,
    ended_early_count: 0,
    total_completed_focus_seconds: 0,
    average_completed_focus_seconds: 0,
  });
  const [distractionDna, setDistractionDna] = useState(null);
  const [distractionDnaError, setDistractionDnaError] = useState(false);
  const [predictiveFocus, setPredictiveFocus] = useState(null);
  const [predictiveFocusError, setPredictiveFocusError] = useState(false);
  const [intervention, setIntervention] = useState(null);
  const [interventionError, setInterventionError] = useState(false);
  const interventionRequestGeneration = useRef(0);
  const acknowledgedDeepFocusResults = useRef(new Set());
  const [deepFocusMetrics, setDeepFocusMetrics] = useState(null);
  const [deepFocusResult, setDeepFocusResult] = useState(null);
  const sessionActionInFlightRef = useRef(false);
  const sessionRefreshGenerationRef = useRef(0);
  const [selectedFocusMinutes, setSelectedFocusMinutes] = useState(25);
  const [countdownNow, setCountdownNow] = useState(() => Date.now());
  const [sessionActionError, setSessionActionError] = useState("");
  const [privacySettings, setPrivacySettings] = useState({
    monitoring_enabled: false,
    activity_retention_days: 90,
    default_focus_duration_minutes: 25,
    retention_options_days: [30, 90, 180, 365],
  });
  const [privacyLoading, setPrivacyLoading] = useState(true);
  const [privacySaving, setPrivacySaving] = useState(false);
  const [privacyMessage, setPrivacyMessage] = useState("");
  const [privacyError, setPrivacyError] = useState("");
  const [exportLoading, setExportLoading] = useState(false);
  const [exportMessage, setExportMessage] = useState("");
  const [exportError, setExportError] = useState("");
  const exportInFlightRef = useRef(false);

  useEffect(() => () => {
    voiceStartAttemptRef.current += 1;
    const recognition = voiceRecognitionRef.current;
    if (recognition) {
      recognition.onstart = null;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      recognition.abort();
      voiceRecognitionRef.current = null;
    }
  }, []);

  useEffect(() => {
    let isMounted = true;
    fetch("/api/privacy")
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.error || "Privacy settings are unavailable.");
        }
        if (isMounted) {
          setPrivacySettings(data);
          setSelectedFocusMinutes(data.default_focus_duration_minutes || 25);
          setPrivacyError("");
        }
      })
      .catch((error) => {
        if (isMounted) setPrivacyError(error.message);
      })
      .finally(() => {
        if (isMounted) setPrivacyLoading(false);
      });
    return () => { isMounted = false; };
  }, []);

  const updatePrivacyPreferences = async (changes) => {
    setPrivacySaving(true);
    setPrivacyError("");
    setPrivacyMessage("");
    try {
      const response = await fetch("/api/privacy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(changes),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Unable to save privacy settings.");
      setPrivacySettings(data);
      if (data.default_focus_duration_minutes) {
        setSelectedFocusMinutes(data.default_focus_duration_minutes);
      }
      setPrivacyMessage("Settings saved on this device.");
      return data;
    } catch (error) {
      setPrivacyError(error.message || "Unable to save privacy settings.");
      return null;
    } finally {
      setPrivacySaving(false);
    }
  };

  const setMonitoring = async (enabled) => {
    setPrivacySaving(true);
    setPrivacyError("");
    setPrivacyMessage("");
    try {
      const response = await fetch("/api/monitoring", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Monitoring could not be changed.");
      setPrivacySettings((current) => ({ ...current, monitoring_enabled: data.monitoring_enabled }));
      setActivity((current) => ({ ...current, status: data.monitoring_enabled ? "active" : "paused" }));
      setPrivacyMessage(data.monitoring_enabled ? "Monitoring resumed." : "Monitoring paused. Existing history was kept.");
    } catch (error) {
      setPrivacyError(error.message || "Monitoring could not be changed.");
    } finally {
      setPrivacySaving(false);
    }
  };

  const retryPrivacySettings = async () => {
    setPrivacyLoading(true);
    setPrivacyError("");
    try {
      const [privacyResponse, monitoringResponse] = await Promise.all([
        fetch("/api/privacy"),
        fetch("/api/monitoring"),
      ]);
      const [preferences, monitoringState] = await Promise.all([
        privacyResponse.json(),
        monitoringResponse.json(),
      ]);
      if (!privacyResponse.ok || !monitoringResponse.ok) {
        throw new Error("Privacy settings are still unavailable.");
      }
      setPrivacySettings({
        ...preferences,
        monitoring_enabled: monitoringState.monitoring_enabled,
      });
      setSelectedFocusMinutes(preferences.default_focus_duration_minutes || 25);
      setPrivacyMessage("");
    } catch (error) {
      setPrivacyError(error.message || "Privacy settings are still unavailable.");
    } finally {
      setPrivacyLoading(false);
    }
  };

  const deleteActivityHistory = async () => {
    const confirmed = window.confirm(
      "Delete all recorded automatic activity history from this device? Focus Session records will be kept. This cannot be undone."
    );
    if (!confirmed) return;
    setPrivacySaving(true);
    setPrivacyError("");
    setPrivacyMessage("");
    try {
      const response = await fetch("/api/privacy/activity/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: true }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Activity history could not be deleted.");
      setPrivacyMessage(`Deleted ${data.deleted_activity_records} activity records. Focus Session history was preserved.`);
      setActivity((current) => ({ ...current, title: "No recorded activity", process: "Unknown" }));
      setTodayStats({ focus_seconds: 0, distraction_seconds: 0, distraction_count: 0, available: false, focus_share_available: false, classified_activity_seconds: 0 });
      setSessionStats((current) => ({ ...current, recent_sessions: [], focus_session_count: 0, distraction_session_count: 0, neutral_session_count: 0 }));
      setBaseline((current) => ({ ...current, data_available: false, activity_records: 0, total_sessions: 0 }));
      setDistractionDna(null);
      setDistractionDnaError(false);
      setPredictiveFocus(null);
      setPredictiveFocusError(false);
    } catch (error) {
      setPrivacyError(error.message || "Activity history could not be deleted.");
    } finally {
      setPrivacySaving(false);
    }
  };

  const exportMyData = async () => {
    if (exportInFlightRef.current) return;
    exportInFlightRef.current = true;
    setExportLoading(true);
    setExportMessage("");
    setExportError("");
    try {
      const response = await fetch("/api/privacy/export");
      const contentType = response.headers.get("content-type") || "";
      if (!response.ok) {
        throw new Error("FocusAI could not prepare the data export. Try again later.");
      }
      if (!contentType.toLowerCase().includes("application/json")) {
        throw new Error("FocusAI returned an unexpected export format.");
      }

      const text = await response.text();
      const payload = parseDataExport(text);
      const filename = getExportFilename(
        response.headers.get("content-disposition"),
      );
      downloadDataExport(text, filename);
      setExportMessage(payload.empty
        ? "The JSON download has started. No stored activity or session records were present."
        : "The JSON download has started. Check your browser's downloads.");
    } catch (error) {
      setExportError(error.message || "The data export could not be downloaded.");
    } finally {
      exportInFlightRef.current = false;
      setExportLoading(false);
    }
  };

  const selectFocusDuration = (minutes) => {
    setSelectedFocusMinutes(minutes);
    updatePrivacyPreferences({ default_focus_duration_minutes: minutes });
  };

  const acknowledgeDeepFocusResult = (result) => {
    const resultId = result?.result_id;
    if (!resultId || acknowledgedDeepFocusResults.current.has(resultId)) return;
    acknowledgedDeepFocusResults.current.add(resultId);
    fetch("/api/user-session/result/ack", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result_id: resultId }),
    }).catch(() => {
      acknowledgedDeepFocusResults.current.delete(resultId);
    });
  };

  const applyUserSessionData = (data) => {
    setUserSession(data.active_session || null);
    setDeepFocusMetrics(data.deep_focus_metrics || null);
    if (data.deep_focus_result) {
      setDeepFocusResult(data.deep_focus_result);
      acknowledgeDeepFocusResult(data.deep_focus_result);
    }
    setRecentUserFocusSessions(data.recent_focus_sessions || []);
    setUserFocusSummary(data.focus_summary || {
      completed_count: 0,
      ended_early_count: 0,
      total_completed_focus_seconds: 0,
      average_completed_focus_seconds: 0,
    });
  };

  const refreshUserSession = async () => {
    const requestGeneration = ++sessionRefreshGenerationRef.current;
    const response = await fetch("/api/user-session");
    if (!response.ok) throw new Error("FocusAI could not refresh the session state.");
    const data = await response.json();
    if (requestGeneration === sessionRefreshGenerationRef.current) {
      applyUserSessionData(data);
    }
    return data;
  };

  const launchVoiceRecognition = (info, config) => {
    const { SpeechRecognition } = info;
    const recognition = new SpeechRecognition();
    if (info.supportsLocalProcessing) {
      recognition.processLocally = Boolean(config.processLocally);
    }
    recognition.lang = config.lang || DEFAULT_VOICE_LANG;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    finalizedVoiceResultsRef.current = new Set();
    voiceStopRequestedRef.current = false;
    setVoiceMode(config.mode);
    setVoiceError("");
    setVoiceInterimTranscript("");
    setVoiceStatus("starting");
    voiceRecognitionRef.current = recognition;

    const retryWithBrowserFallback = () => {
      recognition.onstart = null;
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      if (voiceRecognitionRef.current === recognition) {
        voiceRecognitionRef.current = null;
      }
      try {
        recognition.abort();
      } catch {
        // Ignore abort errors from a failed local session.
      }
      launchVoiceRecognition(info, {
        mode: "browser",
        processLocally: false,
        lang: DEFAULT_VOICE_LANG,
      });
    };

    recognition.onstart = () => {
      if (voiceRecognitionRef.current !== recognition) {
        return;
      }
      setVoiceListening(true);
      setVoiceStatus("listening");
    };

    recognition.onresult = (event) => {
      if (voiceRecognitionRef.current !== recognition) {
        return;
      }
      let interimText = "";

      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const alternative = result[0];
        const text = alternative?.transcript?.trim();

        if (!text) {
          continue;
        }

        if (result.isFinal) {
          if (!finalizedVoiceResultsRef.current.has(index)) {
            finalizedVoiceResultsRef.current.add(index);
            voiceAnalysisRequestRef.current += 1;
            setVoiceAnalysis(null);
            setVoiceAnalysisLoading(false);
            setVoiceAnalysisError("");
            setVoiceTranscript((current) => [
              ...current,
              {
                text,
                source: "voice",
                timestamp: new Date().toISOString(),
                confidence: Number.isFinite(alternative.confidence)
                  ? alternative.confidence
                  : null,
              },
            ]);
          }
        } else {
          interimText += `${interimText ? " " : ""}${text}`;
        }
      }

      setVoiceInterimTranscript(interimText);
      setVoiceStatus(interimText ? "transcribing" : "listening");
    };

    recognition.onerror = (event) => {
      if (voiceRecognitionRef.current !== recognition) {
        return;
      }
      if (shouldFallbackToBrowserRecognition(config, event.error) && !voiceStopRequestedRef.current) {
        retryWithBrowserFallback();
        return;
      }
      if (event.error === "aborted" && voiceStopRequestedRef.current) {
        return;
      }
      setVoiceError(getVoiceErrorMessage(event.error));
      setVoiceStatus("error");
      setVoiceListening(false);
      setVoiceInterimTranscript("");
    };

    recognition.onend = () => {
      if (voiceRecognitionRef.current !== recognition) {
        return;
      }
      voiceRecognitionRef.current = null;
      setVoiceListening(false);
      setVoiceInterimTranscript("");
      setVoiceStatus((current) => {
        if (current === "error") {
          return current;
        }
        return voiceStopRequestedRef.current ? "idle" : "ended";
      });
    };

    try {
      recognition.start();
    } catch {
      if (shouldFallbackToBrowserRecognition(config, "service-not-allowed") && !voiceStopRequestedRef.current) {
        retryWithBrowserFallback();
        return;
      }
      if (voiceRecognitionRef.current === recognition) {
        voiceRecognitionRef.current = null;
      }
      setVoiceListening(false);
      setVoiceStatus("error");
      setVoiceError("The browser could not start speech recognition.");
    }
  };

  const startVoiceRecognition = async () => {
    const info = getSpeechRecognitionInfo();
    if (!info) {
      setVoiceStatus("unsupported");
      setVoiceMode(null);
      setVoiceListening(false);
      return;
    }

    if (voiceRecognitionRef.current || voiceStatus === "starting") {
      return;
    }

    const attemptId = voiceStartAttemptRef.current + 1;
    voiceStartAttemptRef.current = attemptId;
    voiceStopRequestedRef.current = false;
    setVoiceError("");
    setVoiceInterimTranscript("");
    setVoiceStatus("starting");

    const config = await resolveSpeechRecognitionConfig(info);
    if (
      voiceStartAttemptRef.current !== attemptId ||
      voiceStopRequestedRef.current ||
      !config
    ) {
      if (voiceStartAttemptRef.current === attemptId && !voiceRecognitionRef.current) {
        setVoiceStatus(config ? "idle" : "unsupported");
      }
      return;
    }

    launchVoiceRecognition(info, config);
  };

  const stopVoiceRecognition = () => {
    voiceStartAttemptRef.current += 1;
    voiceStopRequestedRef.current = true;
    const recognition = voiceRecognitionRef.current;
    if (recognition) {
      try {
        recognition.stop();
      } catch {
        voiceRecognitionRef.current = null;
        setVoiceListening(false);
        setVoiceStatus("idle");
        setVoiceInterimTranscript("");
      }
    } else {
      setVoiceListening(false);
      setVoiceStatus("idle");
      setVoiceInterimTranscript("");
    }
  };

  const clearVoiceTranscript = () => {
    voiceAnalysisRequestRef.current += 1;
    setVoiceTranscript([]);
    setVoiceInterimTranscript("");
    setVoiceAnalysis(null);
    setVoiceAnalysisLoading(false);
    setVoiceAnalysisError("");
  };

  const analyzeVoiceTranscript = async () => {
    const text = voiceTranscript.map((entry) => entry.text).join(" ").trim();
    if (!text) {
      return;
    }

    const requestId = voiceAnalysisRequestRef.current + 1;
    voiceAnalysisRequestRef.current = requestId;
    setVoiceAnalysisLoading(true);
    setVoiceAnalysisError("");

    try {
      const response = await fetch("/api/voice/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      const data = await response.json();

      if (!response.ok || !data.available || !data.analysis) {
        throw new Error(data.error?.message || "Voice analysis is temporarily unavailable.");
      }

      if (voiceAnalysisRequestRef.current === requestId) {
        setVoiceAnalysis(data.analysis);
      }
    } catch (error) {
      if (voiceAnalysisRequestRef.current === requestId) {
        setVoiceAnalysisError(error.message || "Voice analysis is temporarily unavailable.");
      }
    } finally {
      if (voiceAnalysisRequestRef.current === requestId) {
        setVoiceAnalysisLoading(false);
      }
    }
  };

  /* =========================================================
     FETCH DASHBOARD DATA
  ========================================================= */

  useEffect(() => {
    const fetchDashboardData = async () => {
      try {
        const [
          activityResponse,
          statsResponse,
          sessionsResponse,
          baselineResponse,
          comparisonResponse,
        ] = await Promise.all([
          fetchDashboardJson("/api/activity"),
          fetchDashboardJson("/api/today-stats"),
          fetchDashboardJson("/api/sessions"),
          fetchDashboardJson("/api/baseline"),
          fetchDashboardJson("/api/behavior-comparison"),
        ]);

        const activityData = activityResponse;
        const statsData = statsResponse;
        const sessionsData = sessionsResponse;
        const baselineData = baselineResponse;
        const comparisonData = comparisonResponse;

        setActivity(activityData);
        setTodayStats(statsData);
        setSessionStats(sessionsData);
        setBaseline(baselineData);

        setComparison(
          comparisonData.comparison || {
            baseline_available: false,
            current_data_available: false,
            current_data_status: "unavailable",
            focus_session_comparison: "unknown",
            idle_comparison: "unknown",
            switch_comparison: "unknown",
            deviations: [],
            summary: "Not enough personal data yet.",
          }
        );

        // Keep the timer request independent so an unavailable
        // session endpoint cannot take the existing dashboard offline.
        try {
          await refreshUserSession();
        } catch (sessionError) {
          console.error("FocusAI session timer error:", sessionError);
        }

        setBackendOnline(true);
      } catch (error) {
        console.error("FocusAI backend unavailable:", error?.message || "Dashboard request failed.");

        setBackendOnline(false);

        setActivity({
          process: "Offline",
          title: "Backend not connected",
          status: "inactive",
          focus_state: "neutral",
          focus_score: 0,
          focus_reasons: [],
          idle_seconds: 0,
          keyboard_count: 0,
          mouse_count: 0,
          app_switch_count: 0,
          session_duration: 0,

          distraction_intelligence: {
            level: "none",
            score: 0,
            reasons: [],
          },

          behavior_intelligence: {
            level: "none",
            pattern: "normal",
            confidence: 0,
            signals: 0,
            recent_switches: 0,
            reasons: [],
          },
        });
      }
    };

    fetchDashboardData();

    const interval = setInterval(
      fetchDashboardData,
      3000
    );

    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const interval = setInterval(
      () => setCountdownNow(Date.now()),
      1000
    );

    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    let isMounted = true;

    const fetchDistractionDna = async () => {
      try {
        const response = await fetch(
          "/api/distraction-dna"
        );
        if (!response.ok) {
          throw new Error("Distraction DNA request failed");
        }
        const data = await response.json();
        if (isMounted) {
          setDistractionDna(data);
          setDistractionDnaError(false);
        }
      } catch (error) {
        console.error("FocusAI Distraction DNA error:", error);
        if (isMounted) {
          setDistractionDnaError(true);
        }
      }
    };

    fetchDistractionDna();
    const interval = setInterval(fetchDistractionDna, 60000);

    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    let isMounted = true;

    const fetchIntervention = async () => {
      const requestGeneration = ++interventionRequestGeneration.current;
      try {
        const response = await fetch(
          "/api/intervention"
        );
        if (!response.ok) {
          throw new Error("Intervention request failed");
        }
        const data = await response.json();
        if (
          isMounted &&
          requestGeneration === interventionRequestGeneration.current
        ) {
          setIntervention(data);
          setInterventionError(false);
        }
      } catch (error) {
        console.error("FocusAI intervention error:", error);
        if (
          isMounted &&
          requestGeneration === interventionRequestGeneration.current
        ) {
          setInterventionError(true);
        }
      }
    };

    fetchIntervention();
    const interval = setInterval(fetchIntervention, 45000);

    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    let isMounted = true;

    const fetchPredictiveFocus = async () => {
      try {
        const response = await fetch(
          "/api/predictive-focus"
        );
        if (!response.ok) {
          throw new Error("Predictive Focus request failed");
        }
        const data = await response.json();
        if (isMounted) {
          setPredictiveFocus(data);
          setPredictiveFocusError(false);
        }
      } catch (error) {
        console.error("FocusAI Predictive Focus error:", error);
        if (isMounted) {
          setPredictiveFocusError(true);
        }
      }
    };

    fetchPredictiveFocus();
    const interval = setInterval(fetchPredictiveFocus, 60000);

    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, []);

  const runSessionAction = async (path, body = {}) => {
    if (sessionActionInFlightRef.current) return;
    sessionActionInFlightRef.current = true;
    setSessionActionError("");

    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await response.json();

      if (!response.ok) {
        if (isExpiredSessionEndResponse(path, response.status)) {
          try {
            const refreshed = await refreshUserSession();
            const errorMessage = getSessionActionFailureMessage({
              path,
              status: response.status,
              responseMessage: data.error,
              refreshedSession: refreshed.active_session || null,
            });
            if (errorMessage) setSessionActionError(errorMessage);
          } catch {
            setSessionActionError(getSessionActionFailureMessage({
              path,
              status: response.status,
              responseMessage: data.error,
              refreshedSession: undefined,
            }));
          }
          return;
        }
        throw new Error(data.error || "Unable to update the timer.");
      }

      if (data.deep_focus_result) {
        setDeepFocusResult(data.deep_focus_result);
        setDeepFocusMetrics(null);
      }
      if (data.session) {
        setIntervention({
          available: true,
          status: "none",
          should_intervene: false,
          type: "none",
        });
        if (data.session.session_type === "focus") {
          setDeepFocusResult(null);
        }
      }

      await refreshUserSession();
    } catch (error) {
      setSessionActionError(error.message);
    } finally {
      sessionActionInFlightRef.current = false;
    }
  };

  const userSessionRemaining = userSession
    ? getSessionRemainingSeconds(userSession, countdownNow)
    : 0;

  const userSessionElapsed = userSession
    ? getSessionElapsedSeconds(userSession, countdownNow)
    : 0;
  const deepFocusObservation = getDeepFocusObservationStatus(deepFocusMetrics);

  const dismissIntervention = async () => {
    if (!intervention?.intervention_id) {
      setIntervention(null);
      return;
    }

    // Invalidate any GET already in flight before the dismissal POST starts.
    interventionRequestGeneration.current += 1;
    try {
      const response = await fetch("/api/intervention/dismiss", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          intervention_id: intervention.intervention_id,
        }),
      });
      if (!response.ok) {
        throw new Error("Unable to dismiss this recommendation.");
      }
      // Also invalidate polls that raced with the POST.
      interventionRequestGeneration.current += 1;
      setIntervention({
        available: true,
        status: "none",
        should_intervene: false,
        type: "none",
      });
    } catch (error) {
      setSessionActionError(error.message);
    }
  };

  const acceptIntervention = () => {
    if (!intervention?.should_intervene) return;
    const body = {
      intervention_id: intervention.intervention_id,
      intervention_type: intervention.type,
    };
    if (intervention.type === "deep_focus") {
      body.duration_minutes = selectedFocusMinutes;
      runSessionAction("/api/user-session/start", body);
    } else {
      runSessionAction("/api/user-session/break", body);
    }
  };

  const formatCountdown = (seconds) => {
    const minutes = Math.floor(seconds / 60);
    const remainingSeconds = seconds % 60;

    return `${String(minutes).padStart(2, "0")}:${String(remainingSeconds).padStart(2, "0")}`;
  };

  /* =========================================================
     FORMATTERS
  ========================================================= */

  const formatTime = (seconds) => {
    const totalSeconds = Math.max(
      0,
      Number(seconds) || 0
    );

    const hours = Math.floor(
      totalSeconds / 3600
    );

    const minutes = Math.floor(
      (totalSeconds % 3600) / 60
    );

    if (hours > 0) {
      return `${hours}h ${minutes}m`;
    }

    return `${minutes}m`;
  };

  const formatShortDuration = (seconds) => {
    const totalSeconds = Math.max(
      0,
      Number(seconds) || 0
    );

    if (totalSeconds < 60) {
      return `${totalSeconds}s`;
    }

    const minutes = Math.floor(
      totalSeconds / 60
    );

    if (minutes < 60) {
      return `${minutes}m`;
    }

    const hours = Math.floor(
      minutes / 60
    );

    const remainingMinutes =
      minutes % 60;

    if (remainingMinutes === 0) {
      return `${hours}h`;
    }

    return `${hours}h ${remainingMinutes}m`;
  };

  const formatSessionTime = (time) => {
    if (!time) {
      return "--";
    }

    const date = new Date(time);

    if (Number.isNaN(date.getTime())) {
      return "--";
    }

    return date.toLocaleTimeString([], {
      hour: "numeric",
      minute: "2-digit",
    });
  };

  /* =========================================================
     DERIVED DATA
  ========================================================= */

  const dailyStatsDisplay = getDailyStatsDisplay(todayStats, backendOnline);
  const productivity = dailyStatsDisplay.focusSharePercent;

  const timelineSessions =
    sessionStats.recent_sessions || [];

  const timelineTotalSeconds =
    timelineSessions.reduce(
      (total, session) => {
        return (
          total +
          Math.max(
            Number(
              session.duration_seconds
            ) || 1,
            1
          )
        );
      },
      0
    );

  const getTimelineWidth = (session) => {
    const duration = Math.max(
      Number(
        session.duration_seconds
      ) || 1,
      1
    );

    if (timelineTotalSeconds <= 0) {
      return 1;
    }

    return Math.max(
      (duration /
        timelineTotalSeconds) *
        100,
      2
    );
  };

  const getTimelineColor = (state) => {
    if (state === "focused") {
      return "#73e6a1";
    }

    if (state === "distracted") {
      return "#ef6b73";
    }

    return "#777e89";
  };

  const longestFocus =
    sessionStats.longest_focus_session;

  const behavior =
    activity.behavior_intelligence || {};

  const distraction =
    activity.distraction_intelligence || {};

  const focusScore = Number(activity.focus_score);
  const focusScoreValueAvailable =
    activity.focus_score !== null &&
    activity.focus_score !== undefined &&
    Number.isFinite(focusScore) &&
    focusScore >= 0 &&
    focusScore <= 100;

  const liveAssessment = getLiveFocusAssessment({
    activity,
    backendOnline,
    monitoringEnabled: privacyError ? null : privacySettings.monitoring_enabled,
    loading: privacyLoading,
    now: countdownNow,
  });

  const baselineComparisonDisplay = getBaselineComparisonDisplay(
    comparison,
    liveAssessment.isFresh,
  );

  const recommendationEvidenceSource = (() => {
    if (!intervention?.should_intervene) return null;
    const evidence = intervention.evidence || {};
    if (
      evidence.predictive_state === "elevated" &&
      evidence.focus_state &&
      evidence.behavior_pattern
    ) {
      return "Current behavior and a historical prediction";
    }
    if (
      intervention.type === "reset" &&
      evidence.focus_state === "distracted" &&
      evidence.distraction_intensity === "high" &&
      evidence.recent_distraction_episodes != null &&
      Number.isFinite(Number(evidence.recent_distraction_episodes))
    ) {
      return "Current behavior signals";
    }
    if (
      intervention.type === "break" &&
      evidence.focus_state === "focused" &&
      evidence.session_duration_seconds != null &&
      Number.isFinite(Number(evidence.session_duration_seconds))
    ) {
      return "Current monitored focus duration";
    }
    return null;
  })();

  const focusTimeProgress = Math.min(
    ((dailyStatsDisplay.available ? todayStats.focus_seconds : 0) /
      18000) *
      100,
    100
  );

  /* =========================================================
     RENDER
  ========================================================= */

  return (
    <div className="app">

      {/* =====================================================
          SIDEBAR
      ===================================================== */}

      <aside className="sidebar">

        <div className="logo">

          <div className="logo-icon">
            F
          </div>

          <div>
            <h2
              style={{
                color: "#f1f4f8",
              }}
            >
              FocusAI
            </h2>

            <span
              style={{
                color: "#687386",
              }}
            >
              Digital Wellbeing
            </span>
          </div>

        </div>

        <nav>

          <p className="nav-label">
            WORKSPACE
          </p>

          {navigationItems.slice(0, 5).map(({ label, icon: Icon }) => (
            <button
              key={label}
              type="button"
              className={`nav-item${activePage === label ? " active" : ""}`}
              aria-current={activePage === label ? "page" : undefined}
              onClick={() => setActivePage(label)}
            >
              <Icon size={19} />
              {label}
            </button>
          ))}

          <p className="nav-label second">
            SYSTEM
          </p>

          {navigationItems.slice(5).map(({ label, icon: Icon }) => (
            <button
              key={label}
              type="button"
              className={`nav-item${activePage === label ? " active" : ""}`}
              aria-current={activePage === label ? "page" : undefined}
              onClick={() => setActivePage(label)}
            >
              <Icon size={19} />
              {label}
            </button>
          ))}

        </nav>

        <div className="sidebar-bottom">

          <div
            className="status-dot"
            style={{
              background: backendOnline
                ? "#73e6a1"
                : "#ef6b73",

              boxShadow: backendOnline
                ? "0 0 10px rgba(115,230,161,0.6)"
                : "0 0 10px rgba(239,107,115,0.6)",
            }}
          />

          <div>
            <strong>
              FocusAI Engine
            </strong>

            <span>
              {backendOnline
                ? "Monitoring active"
                : "Backend offline"}
            </span>
          </div>

        </div>

      </aside>

      {/* =====================================================
          MAIN
      ===================================================== */}

      <main className="main">

        {activePage === "Dashboard" && (
          <>

        {/* ===================================================
            HEADER

            IMPORTANT:
            Explicit colors here prevent app.css from
            making these texts black.
        =================================================== */}

        <header
          className="topbar"
          style={{
            color: "#e9edf2",
          }}
        >

          <div>

            <p
              className="eyebrow"
              style={{
                color: "#73e6a1",
              }}
            >
              GOOD EVENING
            </p>

            <h1
              style={{
                color: "#f4f6f8",
              }}
            >
              Your focus dashboard
            </h1>

            <p
              className="subtitle"
              style={{
                color: "#8993a3",
              }}
            >
              Understand your work.
              Improve your focus.
            </p>

          </div>

          <div className="header-right">

            <div className="live">

              <span
                style={{
                  background: backendOnline
                    ? "#73e6a1"
                    : "#ef6b73",

                  boxShadow: backendOnline
                    ? "0 0 10px rgba(115,230,161,0.6)"
                    : "0 0 10px rgba(239,107,115,0.6)",
                }}
              />

              {backendOnline
                ? "LIVE"
                : "OFFLINE"}

            </div>

            <div
              className="date"
              style={{
                color: "#778295",
              }}
            >
              {new Date().toLocaleDateString(
                "en-IN",
                {
                  weekday: "long",
                  month: "long",
                  day: "numeric",
                }
              )}
            </div>

          </div>

        </header>

        {/* ===================================================
            TOP STAT CARDS
        =================================================== */}

        <section className="stats-grid">

          {/* CURRENT STATUS AND SCORE */}

          <div className="card focus-score">

            <div className="card-header">

              <div>

                <p className="card-label">
                  CURRENT FOCUS STATUS
                </p>

                <div className="focus-score-number" aria-live="polite">
                  {liveAssessment.label}
                </div>

              </div>

              <div
                className="score-ring"
                style={{
                  background: `conic-gradient(
                    #f3f5f7 ${liveAssessment.isFresh && focusScoreValueAvailable ? focusScore * 3.6 : 0}deg,
                    #272d36 ${liveAssessment.isFresh && focusScoreValueAvailable ? focusScore * 3.6 : 0}deg
                  )`,
                }}
              >

                <div className="score-value">
                  {liveAssessment.isFresh && focusScoreValueAvailable ? `${focusScore}%` : "—"}
                </div>

              </div>

            </div>

            <div className="progress">

              <div
                className="progress-fill"
                style={{
                  width: `${liveAssessment.isFresh && focusScoreValueAvailable ? focusScore : 0}%`,
                }}
              />

            </div>

            <p className="card-footer">

              {liveAssessment.isFresh
                ? focusScoreValueAvailable
                  ? <><span className="positive">LIVE</span>{" "}focus score</>
                  : "Current focus score is unavailable."
                : liveAssessment.message}

            </p>

          </div>

          {/* FOCUS TIME */}

          <div className="card">

            <p className="card-label">
              FOCUS TIME
            </p>

            <div className="big-number">
              {dailyStatsDisplay.available
                ? formatTime(todayStats.focus_seconds)
                : "—"}
            </div>

            <div className="small-row">

              <Clock3 size={16} />

              {dailyStatsDisplay.available
                ? "Goal: 5h 00m"
                : dailyStatsDisplay.message}

            </div>

            <div className="mini-progress">

              <div
                style={{
                  width: `${focusTimeProgress}%`,
                }}
              />

            </div>

          </div>

          {/* DISTRACTIONS */}

          <div className="card">

            <p className="card-label">
              DISTRACTED ACTIVITY RECORDS
            </p>

            <div className="big-number">
              {dailyStatsDisplay.available
                ? dailyStatsDisplay.distractionRecords
                : "—"}
            </div>

            <div className="small-row">

              <Zap size={16} />

              <span className="warning">
                {dailyStatsDisplay.available
                  ? `${formatTime(todayStats.distraction_seconds)} tracked · record count, not episodes`
                  : dailyStatsDisplay.message}
              </span>

            </div>

          </div>

          {/* PRODUCTIVITY */}

          <div className="card">

            <p className="card-label">
              TRACKED FOCUS SHARE
            </p>

            <div className="big-number">
              {productivity == null ? "—" : `${productivity}%`}
            </div>

            <div className="small-row">

              <BarChart3 size={16} />

              {productivity == null
                ? dailyStatsDisplay.available
                  ? "Not enough classified activity for a focus share"
                  : dailyStatsDisplay.message
                : "Focus / tracked activity; not productivity"}

            </div>

          </div>

        </section>

        {/* ===================================================
            CURRENT ACTIVITY + AI INSIGHT
        =================================================== */}

        <section className="content-grid">

          {/* CURRENT ACTIVITY */}

          <div className="card activity-card">

            <div className="section-heading">

              <div>

                <p className="card-label">CURRENT ACTIVITY</p>

              </div>

              <div className="active-badge" style={{ color: liveAssessment.isFresh ? "#73e6a1" : "#efb35e" }} aria-live="polite">

                <span style={{
                  background: liveAssessment.isFresh ? "#73e6a1" : "#efb35e",
                  boxShadow: liveAssessment.isFresh ? "0 0 10px rgba(115,230,161,0.65)" : "none",
                }} />

                {liveAssessment.status === "focused" || liveAssessment.status === "potentially_distracted"
                  ? "LIVE ASSESSMENT"
                  : liveAssessment.status.replace(/_/g, " ").toUpperCase()}

              </div>

            </div>

            {liveAssessment.isFresh ? <div className="activity-main">

              <div className="app-icon">
                <Monitor size={30} />
              </div>

              <div className="activity-info">

                <h2>
                  {activity.process}
                </h2>

                <p>
                  {activity.title}
                </p>

              </div>

              <div className="activity-time">

                <Clock3 size={17} />

                <strong>
                  {formatShortDuration(
                    activity.session_duration
                  )}
                </strong>

              </div>

            </div> : <p style={{ marginTop: "20px", color: "#8993a3", fontSize: "11px" }}>
              {liveAssessment.status === "paused"
                ? "Pause is intentional. Resume monitoring when you want live activity assessment."
                : "Current application details are hidden until a fresh activity snapshot is available."}
            </p>}

            {liveAssessment.isFresh && <div className="activity-details">

              <div>

                <span>
                  STATUS
                </span>

                <strong>
                  <i />
                  {activity.status}
                </strong>

              </div>

              <div>

                <span>
                  CONTEXT
                </span>

                <strong
                  className={`focus-state ${
                    activity.focus_state
                  }`}
                >
                  {activity.focus_state?.toUpperCase() ||
                    "NEUTRAL"}
                </strong>

              </div>

              <div>

                <span>
                  KEYBOARD
                </span>

                <strong>
                  {activity.keyboard_count ?? 0}
                </strong>

              </div>

              <div>

                <span>
                  MOUSE
                </span>

                <strong>
                  {activity.mouse_count ?? 0}
                </strong>

              </div>

              <div>

                <span>
                  IDLE
                </span>

                <strong>
                  {activity.idle_seconds ?? 0}s
                </strong>

              </div>

              <div>

                <span>
                  APP SWITCHES
                </span>

                <strong>
                  {activity.app_switch_count ?? 0}
                </strong>

              </div>

            </div>}

          </div>

          {/* AI INSIGHT */}

          <div className="card ai-card">

            <div className="ai-title">

              <div className="ai-icon">
                <Brain size={21} />
              </div>

              <div>

                <p className="card-label">
                  FOCUSAI INSIGHT
                </p>

                <h3>{liveAssessment.isFresh
                  ? (liveAssessment.reasoning?.summary || "Detailed reasoning is not available for this snapshot.")
                  : liveAssessment.message}</h3>

              </div>

            </div>

            <div className="ai-text">

              {liveAssessment.isFresh && (activity.ai_reasoning?.reasons?.length
                ? activity.ai_reasoning.reasons
                : activity.focus_reasons)?.length >
              0 ? (

                <ul>

                  {(activity.ai_reasoning?.reasons?.length
                    ? activity.ai_reasoning.reasons
                    : activity.focus_reasons).map(
                    (reason, index) => (
                      <li key={index}>
                        {reason}
                      </li>
                    )
                  )}

                </ul>

              ) : liveAssessment.isFresh ? (

                <p>
                  No additional supporting observations are available.
                </p>
              ) : null}

              {liveAssessment.isFresh && liveAssessment.reasoning?.confidence_level && (
                <p
                  style={{
                    marginTop: "10px",
                    fontSize: "9px",
                    color: "#687383",
                  }}
                >
                  Evidence strength: {activity.ai_reasoning.confidence_level}
                </p>
              )}

              <p style={{ marginTop: "10px", fontSize: "9px", color: "#687383" }}>
                Compared with your personal baseline: {baselineComparisonDisplay.headline} · {baselineComparisonDisplay.detail}.
              </p>

            </div>

            <button className="insight-button" type="button" onClick={() => setActivePage("AI Insights")}>

              View detailed insight

              <ChevronRight size={17} />

            </button>

          </div>

        </section>

        {/* ===================================================
            HISTORICAL CONTEXT
        =================================================== */}

        <section className="baseline-section" style={{ marginTop: "18px" }}>
          <div className="card personal-baseline">
            <div className="section-heading">
              <div>
                <p className="card-label">WHAT YOUR HISTORY SUGGESTS</p>
                <h3>Personal patterns and historical predictions</h3>
              </div>
              <button
                className="break-button"
                type="button"
                style={{ marginTop: 0, display: "inline-flex", alignItems: "center", gap: "6px" }}
                onClick={() => setActivePage("Analytics")}
              >
                View analytics <ChevronRight size={15} />
              </button>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: "14px", marginTop: "16px" }}>
              <div className="baseline-item">
                <span>PERSONAL BASELINE</span>
                <strong>
                  {baseline.data_available
                    ? String(baseline.total_sessions ?? 0) + " valid activity sessions"
                    : "Not enough valid history"}
                </strong>
                <small>
                  {baseline.data_available
                    ? baseline.focus_session_count > 0
                      ? "Average observed focus session: " + formatShortDuration(baseline.average_focus_session)
                      : "No valid focus-session average is available yet."
                    : "FocusAI will show this comparison when usable history is available."}
                </small>
              </div>

              <div className="baseline-item">
                <span>DISTRACTION DNA - HISTORICAL</span>
                <strong>
                  {distractionDnaError
                    ? "Temporarily unavailable"
                    : !distractionDna
                      ? "Loading history..."
                      : distractionDna.status === "no_history"
                        ? "No history yet"
                        : distractionDna.available === true && distractionDna.distraction?.episode_count != null
                          ? String(distractionDna.distraction.episode_count) + " observed episodes"
                          : "Not enough valid history"}
                </strong>
                <small>
                  {distractionDnaError
                    ? "Historical activity could not be read."
                    : distractionDna?.availability_message ||
                      (distractionDna?.status === "ready"
                        ? "Recorded patterns describe observed activity, not its cause."
                        : "Historical patterns are shown only when supported by recorded data.")}
                </small>
              </div>

              <div className="baseline-item">
                <span>PREDICTIVE FOCUS - PREDICTION</span>
                <strong style={{ textTransform: "capitalize" }}>
                  {predictiveFocusError
                    ? "Temporarily unavailable"
                    : predictiveFocus?.state === "insufficient_data"
                      ? "Insufficient history"
                      : predictiveFocus?.state
                        ? predictiveFocus.state + " historical signal"
                        : "Loading prediction..."}
                </strong>
                <small>
                  {predictiveFocusError
                    ? "Historical prediction data could not be read."
                    : predictiveFocus?.summary ||
                      "FocusAI will show a prediction when historical evidence is sufficient."}
                  {predictiveFocus?.available === true && predictiveFocus.risk_score != null
                    ? " Evidence score " + predictiveFocus.risk_score + "/100 - " + predictiveFocus.confidence_level + " evidence."
                    : ""}
                </small>
              </div>
            </div>

            <p style={{ marginTop: "12px", fontSize: "9px", color: "#687383" }}>
              Predictions describe historical patterns; the evidence score is not a probability. Full trends and session comparisons remain in Analytics.
            </p>
          </div>
        </section>

        {/* ===================================================
            YOUR NEXT ACTION
        =================================================== */}

        <section className="baseline-section" style={{ marginTop: "18px" }}>
          <div className="card personal-baseline">
            <div className="section-heading">
              <div>
                <p className="card-label">YOUR NEXT ACTION</p>
                <h3>FocusAI support, when useful</h3>
              </div>
              <div className="baseline-status">USER CONTROLLED</div>
            </div>

            {userSession ? (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#818b9b" }}>
                Your {userSession.session_type === "focus" ? "focus" : "break"} session is active. FocusAI will not replace it with another recommendation.
              </p>
            ) : !liveAssessment.isFresh ? (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#818b9b" }}>
                {liveAssessment.status === "paused"
                  ? "Recommendations are quiet while monitoring is paused. Your session controls remain available."
                  : "A fresh activity snapshot is needed before FocusAI can recommend an action."}
              </p>
            ) : interventionError ? (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#efb35e" }}>
                Recommendations are temporarily unavailable. Your monitoring and session controls still work.
              </p>
            ) : !intervention ? (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#818b9b" }}>
                Checking current and historical FocusAI signals...
              </p>
            ) : intervention.should_intervene ? (
              <div style={{ marginTop: "14px" }}>
                <p style={{ fontSize: "11px", color: "#d9dde3", lineHeight: "1.5" }}>
                  {intervention.message}
                </p>
                <p style={{ marginTop: "6px", fontSize: "9px", color: "#818b9b" }}>
                  Why this recommendation? {intervention.reason}
                </p>
                {recommendationEvidenceSource && (
                  <p style={{ marginTop: "5px", fontSize: "9px", color: "#687383" }}>
                    Evidence source: {recommendationEvidenceSource}.
                  </p>
                )}
                {intervention.type === "deep_focus" && (
                  <div style={{ display: "flex", gap: "7px", marginTop: "12px" }}>
                    {[25, 45, 60].map((minutes) => (
                      <button
                        key={minutes}
                        type="button"
                        aria-pressed={selectedFocusMinutes === minutes}
                        onClick={() => selectFocusDuration(minutes)}
                        style={{
                          flex: 1,
                          padding: "7px 5px",
                          border: "1px solid #29332f",
                          borderRadius: "8px",
                          background: selectedFocusMinutes === minutes ? "#18241f" : "#111914",
                          color: selectedFocusMinutes === minutes ? "#9be8b9" : "#818b9b",
                          cursor: "pointer",
                        }}
                      >
                        {minutes} min
                      </button>
                    ))}
                  </div>
                )}
                <div style={{ display: "flex", gap: "8px", marginTop: "12px" }}>
                  <button className="break-button" onClick={acceptIntervention}>
                    {intervention.type === "deep_focus"
                      ? "Start Deep Focus"
                      : intervention.type === "reset"
                        ? "Start 5-minute reset"
                        : "Take a 5-minute break"}
                  </button>
                  <button className="break-button" onClick={dismissIntervention}>
                    Dismiss
                  </button>
                </div>
              </div>
            ) : intervention.status === "insufficient_evidence" ? (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#818b9b" }}>
                FocusAI needs clearer current signals before recommending an action.
              </p>
            ) : (
              <p style={{ marginTop: "14px", fontSize: "10px", color: "#818b9b" }}>
                No action is recommended right now. You remain in control of when to focus or take a break.
              </p>
            )}

            {userSession && (
              <button
                className="break-button"
                type="button"
                style={{ marginTop: "12px" }}
                onClick={() => setActivePage("Focus Sessions")}
              >
                Manage active session
              </button>
            )}

            {deepFocusResult && (
              <div style={{ marginTop: "16px", paddingTop: "12px", borderTop: "1px solid #1d242d" }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                  <p className="card-label" style={{ margin: 0 }}>DEEP FOCUS RESULT</p>
                  <button className="break-button" onClick={() => setDeepFocusResult(null)}>Dismiss summary</button>
                </div>
                <p style={{ marginTop: "8px", fontSize: "10px", color: "#aeb5bf" }}>
                  {getDeepFocusSummaryMessage(deepFocusResult)}
                </p>
                <div style={{ display: "flex", flexWrap: "wrap", gap: "12px", marginTop: "8px", fontSize: "9px", color: "#818b9b" }}>
                  <span>{formatShortDuration(deepFocusResult.actual_duration_seconds)} / {formatShortDuration(deepFocusResult.planned_duration_seconds)} planned</span>
                  <span>{formatDeepFocusMetric(deepFocusResult, "distraction_count")} observed distraction(s)</span>
                  <span>{formatDeepFocusMetric(deepFocusResult, "interruptions")} focused interruptions</span>
                  <span>{formatDeepFocusMetric(deepFocusResult, "switch_count")} confirmed app switch(es)</span>
                  <span>{deepFocusResult.focus_quality?.available
                    ? String(Math.round(deepFocusResult.focus_quality.tracked_focus_share * 100)) + "% tracked focus share" + (getDeepFocusObservationStatus(deepFocusResult).status === "partial" ? " (observed period)" : "")
                    : getDeepFocusObservationStatus(deepFocusResult).status === "unavailable"
                      ? "Not enough monitoring data for focus share"
                      : "No classified focus data"}</span>
                </div>
                <p style={{ marginTop: "7px", fontSize: "8px", color: "#59616d" }}>
                  {getDeepFocusObservationStatus(deepFocusResult).message} {deepFocusResult.metrics_note}
                </p>
              </div>
            )}
          </div>
        </section>

        {/* ===================================================
            LOWER SECTION
        =================================================== */}

        <section className="lower-grid">

          {/* =================================================
              FOCUS TIMELINE
          ================================================= */}

          <div className="card timeline">

            <div className="section-heading">

              <div>

                <p className="card-label">
                  TODAY
                </p>

                <h3>
                  Focus timeline
                </h3>

              </div>

              <span className="muted">
                Recent activity
              </span>

            </div>

            {timelineSessions.length > 0 ? (

              <>

                {/* TIMELINE BAR */}

                <div
                  style={{
                    display: "flex",
                    flexDirection: "row",
                    alignItems: "stretch",
                    gap: "3px",
                    width: "100%",
                    height: "42px",
                    marginTop: "25px",
                    overflow: "hidden",
                    borderRadius: "6px",
                    background: "#171b22",
                  }}
                >

                  {timelineSessions.map(
                    (session, index) => {

                      const state =
                        session.state ||
                        "neutral";

                      const background =
                        getTimelineColor(
                          state
                        );

                      return (
                        <div
                          key={`${session.id}-${index}`}
                          title={`${session.apps?.join(
                            ", "
                          ) || "Unknown"} • ${state} • ${formatShortDuration(
                            session.duration_seconds
                          )}`}
                          style={{
                            width: `${getTimelineWidth(
                              session
                            )}%`,
                            minWidth: "4px",
                            height: "100%",
                            flexShrink: 0,
                            borderRadius: "4px",
                            background,
                            cursor: "pointer",
                            transition:
                              "opacity 0.2s",
                          }}
                          onMouseEnter={(
                            event
                          ) => {
                            event.currentTarget.style.opacity =
                              "0.65";
                          }}
                          onMouseLeave={(
                            event
                          ) => {
                            event.currentTarget.style.opacity =
                              "1";
                          }}
                        />
                      );
                    }
                  )}

                </div>

                {/* TIMELINE LEGEND */}

                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    gap: "20px",
                    marginTop: "12px",
                    fontSize: "9px",
                    color: "#626a77",
                  }}
                >

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >

                    <span
                      style={{
                        width: "6px",
                        height: "6px",
                        borderRadius: "50%",
                        background: "#73e6a1",
                      }}
                    />

                    Focused

                  </div>

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >

                    <span
                      style={{
                        width: "6px",
                        height: "6px",
                        borderRadius: "50%",
                        background: "#ef6b73",
                      }}
                    />

                    Distracted

                  </div>

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >

                    <span
                      style={{
                        width: "6px",
                        height: "6px",
                        borderRadius: "50%",
                        background: "#777e89",
                      }}
                    />

                    Neutral

                  </div>

                </div>

                {/* RECENT SESSION LIST */}

                <div
                  style={{
                    marginTop: "17px",
                    borderTop:
                      "1px solid #1b2028",
                    width: "100%",
                  }}
                >

                  {timelineSessions
                    .slice()
                    .reverse()
                    .slice(0, 5)
                    .map(
                      (
                        session,
                        index
                      ) => {

                        const state =
                          session.state ||
                          "neutral";

                        const dotColor =
                          getTimelineColor(
                            state
                          );

                        const apps =
                          session.apps ||
                          [];

                        return (
                          <div
                            key={`${session.id}-row-${index}`}
                            style={{
                              display: "flex",
                              alignItems:
                                "center",
                              width: "100%",
                              minHeight:
                                "48px",
                              gap: "10px",
                              borderBottom:
                                "1px solid #181d25",
                            }}
                          >

                            <div
                              style={{
                                width: "6px",
                                minWidth: "6px",
                                height: "6px",
                                borderRadius:
                                  "50%",
                                background:
                                  dotColor,
                                boxShadow:
                                  state ===
                                  "focused"
                                    ? "0 0 8px rgba(115,230,161,0.35)"
                                    : state ===
                                      "distracted"
                                    ? "0 0 8px rgba(239,107,115,0.3)"
                                    : "none",
                              }}
                            />

                            <div
                              style={{
                                flex: 1,
                                minWidth: 0,
                              }}
                            >

                              <div
                                style={{
                                  color:
                                    "#d9dde3",
                                  fontSize:
                                    "10px",
                                  fontWeight:
                                    600,
                                  lineHeight:
                                    "1.2",
                                  overflow:
                                    "hidden",
                                  textOverflow:
                                    "ellipsis",
                                  whiteSpace:
                                    "nowrap",
                                }}
                              >
                                {apps.length >
                                0
                                  ? apps.join(
                                      ", "
                                    )
                                  : "Unknown activity"}
                              </div>

                              <div
                                style={{
                                  marginTop:
                                    "3px",
                                  color:
                                    "#555d69",
                                  fontSize:
                                    "8px",
                                  lineHeight:
                                    "1.2",
                                }}
                              >
                                {state.toUpperCase()}
                              </div>

                            </div>

                            <div
                              style={{
                                width:
                                  "65px",
                                minWidth:
                                  "65px",
                                display:
                                  "flex",
                                flexDirection:
                                  "column",
                                alignItems:
                                  "flex-end",
                                justifyContent:
                                  "center",
                                gap: "3px",
                              }}
                            >

                              <span
                                style={{
                                  color:
                                    "#555d69",
                                  fontSize:
                                    "8px",
                                }}
                              >
                                {formatSessionTime(
                                  session.start_time
                                )}
                              </span>

                              <strong
                                style={{
                                  color:
                                    "#9ca3af",
                                  fontSize:
                                    "9px",
                                }}
                              >
                                {formatShortDuration(
                                  session.duration_seconds
                                )}
                              </strong>

                            </div>

                          </div>
                        );
                      }
                    )}

                </div>

              </>

            ) : (

              <div
                style={{
                  minHeight: "145px",
                  marginTop: "20px",
                  border:
                    "1px dashed #242a34",
                  borderRadius: "9px",
                  display: "flex",
                  flexDirection:
                    "column",
                  alignItems: "center",
                  justifyContent:
                    "center",
                  color: "#555d69",
                  textAlign: "center",
                }}
              >

                <Clock3 size={24} />

                <p
                  style={{
                    marginTop: "10px",
                    color: "#858d99",
                    fontSize: "10px",
                  }}
                >
                  FocusAI is building
                  your timeline...
                </p>

                <span
                  style={{
                    marginTop: "5px",
                    color: "#4e5560",
                    fontSize: "8px",
                  }}
                >
                  Activity will appear
                  here as you use your
                  computer.
                </span>

              </div>

            )}

          </div>

          {/* =================================================
              FOCUS STREAK
          =================================================== */}

          <div className="card wellbeing" id="user-focus-sessions">

            <div className="ai-title">

              <div className="wellbeing-icon">
                <Coffee size={21} />
              </div>

              <div>

                <p className="card-label">
                  SESSION & FOCUS HISTORY
                </p>

                <h3>
                  Your longest focus
                  session
                </h3>

              </div>

            </div>

            <div className="streak-number">

              {longestFocus
                ? formatShortDuration(
                    longestFocus.duration_seconds
                  )
                : baseline.data_available
                  ? "No recorded focus session"
                  : "Not enough history"}

            </div>

            {longestFocus ? (

              <p>

                Your longest recorded
                focused activity was{" "}

                <strong>
                  {longestFocus.apps?.join(
                    ", "
                  ) || "your focused app"}
                </strong>
                .

              </p>

            ) : (

              <p>
                {baseline.data_available
                  ? "No valid automatic focus session has been recorded yet."
                  : "A focus streak will appear when valid activity history is available."}
              </p>

            )}

            {userSession ? (
              <div style={{ marginTop: "18px" }}>
                <p className="card-label">
                  {userSession.session_type === "focus"
                    ? "DEEP FOCUS SESSION IN PROGRESS"
                    : "BREAK IN PROGRESS"}
                </p>
                <div
                  className="streak-number"
                  style={{ marginTop: "8px", fontSize: "32px" }}
                >
                  {formatCountdown(userSessionRemaining)}
                </div>
                {userSession.session_type === "focus" && (
                  <>
                    <p style={{ marginTop: "8px", fontSize: "10px", color: "#aeb5bf" }}>
                      {liveAssessment.label}{liveAssessment.isFresh && focusScoreValueAvailable ? " · focus score " + focusScore + "/100" : " · live score unavailable"}
                    </p>
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: "9px", marginTop: "10px" }}>
                      <div className="baseline-item">
                        <span>OBSERVED DISTRACTIONS</span>
                        <strong>{formatDeepFocusMetric(deepFocusMetrics, "distraction_count")}</strong>
                      </div>
                      <div className="baseline-item">
                        <span>CONFIRMED APP SWITCHES{deepFocusMetrics?.switch_count_complete === false ? " · PARTIAL" : ""}</span>
                        <strong>{formatDeepFocusMetric(deepFocusMetrics, "switch_count")}</strong>
                      </div>
                    </div>
                    <p style={{ marginTop: "8px", fontSize: "9px", color: "#687383" }}>
                      {deepFocusObservation.message} Measurements cover observed time only.
                    </p>
                  </>
                )}
                {userSessionRemaining > 0 ? (
                  <button
                    className="break-button"
                    onClick={() => runSessionAction("/api/user-session/end")}
                  >
                    {userSession.session_type === "focus"
                      ? "End Deep Focus early"
                      : "End break early"}
                  </button>
                ) : (
                  <p role="status" style={{ marginTop: "8px", fontSize: "10px", color: "#818b9b" }}>
                    Session time is complete. FocusAI is refreshing its final state.
                  </p>
                )}
              </div>
            ) : (
              <>
                <div
                  style={{
                    display: "flex",
                    gap: "7px",
                    marginTop: "18px",
                  }}
                >
                  {[25, 45, 60].map((minutes) => (
                    <button
                      key={minutes}
                      type="button"
                      aria-pressed={selectedFocusMinutes === minutes}
                      onClick={() => selectFocusDuration(minutes)}
                      style={{
                        flex: 1,
                        padding: "8px 5px",
                        border: "1px solid #29332f",
                        borderRadius: "8px",
                        background:
                          selectedFocusMinutes === minutes
                            ? "#18241f"
                            : "#111914",
                        color:
                          selectedFocusMinutes === minutes
                            ? "#9be8b9"
                            : "#818b9b",
                        cursor: "pointer",
                      }}
                    >
                      {minutes} min
                    </button>
                  ))}
                </div>
                <button
                  className="break-button"
                  onClick={() =>
                    runSessionAction("/api/user-session/start", {
                      duration_minutes: selectedFocusMinutes,
                    })
                  }
                >
                  Start Focus Session
                </button>
                <button
                  className="break-button"
                  style={{ marginTop: "8px" }}
                  onClick={() =>
                    runSessionAction("/api/user-session/break")
                  }
                >
                  Start break
                </button>
              </>
            )}
            {sessionActionError && (
              <p
                role="alert"
                style={{
                  marginTop: "8px",
                  fontSize: "9px",
                  color: "#ef6b73",
                }}
              >
                {sessionActionError}
              </p>
            )}

            <div
              style={{
                marginTop: "16px",
                paddingTop: "13px",
                borderTop: "1px solid #1d242d",
              }}
            >
              <p className="card-label">USER FOCUS SESSIONS</p>
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: "8px",
                  marginTop: "9px",
                  fontSize: "9px",
                  color: "#818b9b",
                }}
              >
                <span>
                  {userFocusSummary.completed_count} completed · {userFocusSummary.ended_early_count} ended early
                </span>
                <span>
                  {formatShortDuration(userFocusSummary.total_completed_focus_seconds)} total
                </span>
              </div>
              <p style={{ marginTop: "5px", fontSize: "9px" }}>
                Average completed session: {formatShortDuration(userFocusSummary.average_completed_focus_seconds)}
              </p>

              {recentUserFocusSessions.length > 0 ? (
                <div style={{ marginTop: "8px" }}>
                  {recentUserFocusSessions.slice(0, 5).map((session) => (
                    <div
                      key={session.id}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        gap: "8px",
                        padding: "7px 0",
                        borderTop: "1px solid #181d25",
                        fontSize: "9px",
                      }}
                    >
                      <span style={{ color: "#818b9b" }}>
                        {formatSessionTime(session.started_at)} · {formatShortDuration(session.planned_duration_seconds ?? session.duration_seconds)} planned
                      </span>
                      <strong style={{ color: session.status === "completed" ? "#73e6a1" : "#efb35e" }}>
                        {formatShortDuration(session.actual_duration_seconds)} · {session.status === "completed" ? "Completed" : "Ended early"}
                      </strong>
                    </div>
                  ))}
                </div>
              ) : (
                <p style={{ marginTop: "8px", fontSize: "9px" }}>
                  Completed focus sessions will appear here.
                </p>
              )}
            </div>

          </div>

        </section>

        {/* ===================================================
            FOOTER
        =================================================== */}

        <footer>
          FocusAI • Your productivity,
          understood.
        </footer>

          </>
        )}

        {activePage !== "Dashboard" && (
          <>
            <header className="topbar" style={{ color: "#e9edf2" }}>
              <div>
                <p className="eyebrow" style={{ color: "#73e6a1" }}>FOCUSAI WORKSPACE</p>
                <h1 style={{ color: "#f4f6f8" }}>{activePage}</h1>
                <p className="subtitle" style={{ color: "#8993a3" }}>
                  {activePage === "Focus Sessions" && "Start, manage, and review your user-controlled focus sessions."}
                  {activePage === "Analytics" && "Explore the focus and activity data FocusAI has recorded."}
                  {activePage === "AI Insights" && "Review current reasoning, historical patterns, and recommendations."}
                  {activePage === "Voice" && "Test user-controlled speech recognition."}
                  {activePage === "Activity" && "See your current activity and recent automatically classified sessions."}
                  {activePage === "Settings" && "Control monitoring and manage local privacy preferences and activity data."}
                </p>
              </div>
              <div className="header-right">
                <div className="live"><span style={{ background: backendOnline ? "#73e6a1" : "#ef6b73" }} />{backendOnline ? "LIVE" : "OFFLINE"}</div>
                <div className="date" style={{ color: "#778295" }}>{new Date().toLocaleDateString("en-IN", { weekday: "long", month: "long", day: "numeric" })}</div>
              </div>
            </header>

            {activePage === "Focus Sessions" && (
              <>
                <section className="content-grid">
                  <div className="card" id="user-focus-sessions">
                    <div className="section-heading">
                      <div><p className="card-label">USER-CONTROLLED SESSION</p><h3>{userSession ? (userSession.session_type === "focus" ? "Deep Focus in progress" : "Break in progress") : "Start a focus session"}</h3></div>
                      <div className="baseline-status">25 / 45 / 60 MIN</div>
                    </div>
                    {userSession ? (
                      <div style={{ marginTop: "16px" }}>
                        <strong style={{ display: "block", fontSize: "34px", color: "#9be8b9" }}>{formatCountdown(userSessionRemaining)}</strong>
                        {userSession.session_type === "focus" && <p style={{ marginTop: "8px", fontSize: "10px" }}>{liveAssessment.isFresh ? `${liveAssessment.label} · focus score ${activity.focus_score}/100` : `${liveAssessment.label} · live score unavailable`} · {formatDeepFocusMetric(deepFocusMetrics, "distraction_count")} observed distractions · {formatDeepFocusMetric(deepFocusMetrics, "switch_count")} confirmed switches · {deepFocusObservation.message}</p>}
                        {userSessionRemaining > 0 ? (
                          <button className="break-button" onClick={() => runSessionAction("/api/user-session/end")}>{userSession.session_type === "focus" ? "End Deep Focus early" : "End break early"}</button>
                        ) : <p role="status" style={{ marginTop: "10px", fontSize: "10px", color: "#8993a3" }}>
                          Session time is complete. FocusAI is recording the final session state.
                        </p>}
                      </div>
                    ) : (
                      <>
                        <div style={{ display: "flex", gap: "8px", marginTop: "18px" }}>
                          {[25, 45, 60].map((minutes) => <button key={minutes} type="button" aria-pressed={selectedFocusMinutes === minutes} className="break-button" style={{ flex: 1, borderColor: selectedFocusMinutes === minutes ? "#73e6a1" : undefined }} onClick={() => selectFocusDuration(minutes)}>{minutes} min</button>)}
                        </div>
                        <button className="break-button" style={{ marginTop: "10px" }} onClick={() => runSessionAction("/api/user-session/start", { duration_minutes: selectedFocusMinutes })}>Start Focus Session</button>
                        <button className="break-button" style={{ marginTop: "8px" }} onClick={() => runSessionAction("/api/user-session/break")}>Start 5-minute break</button>
                      </>
                    )}
                    {sessionActionError && <p role="alert" className="warning">{sessionActionError}</p>}
                  </div>
                  <div className="card">
                    <p className="card-label">MANUAL FOCUS HISTORY</p>
                    <h3>{userFocusSummary.completed_count} completed · {userFocusSummary.ended_early_count} ended early</h3>
                    <p style={{ marginTop: "10px" }}>{formatShortDuration(userFocusSummary.total_completed_focus_seconds)} completed · average {formatShortDuration(userFocusSummary.average_completed_focus_seconds)}</p>
                  </div>
                </section>
                <section className="baseline-section" style={{ marginTop: "18px" }}>
                  <div className="card personal-baseline">
                    <div className="section-heading"><div><p className="card-label">RECENT USER FOCUS SESSIONS</p><h3>Session history</h3></div></div>
                    {recentUserFocusSessions.length > 0 ? recentUserFocusSessions.map((session) => {
                      const savedMetrics = getPersistedDeepFocusMetrics(session);
                      const classifiedSeconds = savedMetrics
                        ? (Number(savedMetrics.focused_seconds) || 0) + (Number(savedMetrics.distracted_seconds) || 0)
                        : 0;
                      return (
                        <div key={session.id} style={{ padding: "12px 0", borderBottom: "1px solid #1d242d", fontSize: "10px" }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: "12px" }}>
                            <span>{formatSessionTime(session.started_at)} · {formatShortDuration(session.planned_duration_seconds ?? session.duration_seconds)} planned</span>
                            <strong style={{ color: session.status === "completed" ? "#73e6a1" : "#efb35e" }}>{formatShortDuration(session.actual_duration_seconds)} · {session.status === "completed" ? "Completed" : "Ended early"}</strong>
                          </div>
                          {savedMetrics ? (
                            <p style={{ marginTop: "6px", color: "#818b9b" }}>
                              {formatDeepFocusMetric(savedMetrics, "distraction_count")} observed distractions · {formatDeepFocusMetric(savedMetrics, "switch_count")} app switches · {formatShortDuration(savedMetrics.focused_seconds)} tracked focused · {formatShortDuration(savedMetrics.distracted_seconds)} tracked distracted · {classifiedSeconds > 0 ? `${Math.round((savedMetrics.focused_seconds / classifiedSeconds) * 100)}% tracked focus share${getDeepFocusObservationStatus(savedMetrics).status === "partial" ? " (observed period)" : ""}` : "No classified focus data"}
                              <br />{getDeepFocusObservationStatus(savedMetrics).message}
                            </p>
                          ) : (
                            <p style={{ marginTop: "6px", color: "#687383" }}>
                              {getPersistedMeasurementUnavailableMessage(session)}
                            </p>
                          )}
                        </div>
                      );
                    }) : <p style={{ marginTop: "12px" }}>Completed focus sessions will appear here.</p>}
                  </div>
                </section>
              </>
            )}

            {activePage === "Analytics" && (
              <>
                <section className="stats-grid">
                  <div className="card"><p className="card-label">TODAY'S FOCUS TIME</p><div className="big-number">{dailyStatsDisplay.available ? formatTime(todayStats.focus_seconds) : "—"}</div>{!dailyStatsDisplay.available && <p className="small-row">{dailyStatsDisplay.message}</p>}</div>
                  <div className="card"><p className="card-label">TRACKED DISTRACTION TIME</p><div className="big-number">{dailyStatsDisplay.available ? formatTime(todayStats.distraction_seconds) : "—"}</div>{!dailyStatsDisplay.available && <p className="small-row">{dailyStatsDisplay.message}</p>}</div>
                  <div className="card"><p className="card-label">DISTRACTED ACTIVITY RECORDS</p><div className="big-number">{dailyStatsDisplay.available ? dailyStatsDisplay.distractionRecords : "—"}</div><p className="small-row">{dailyStatsDisplay.available ? "Record count, not distinct episodes" : dailyStatsDisplay.message}</p></div>
                  <div className="card"><p className="card-label">TRACKED FOCUS SHARE</p><div className="big-number">{productivity == null ? "—" : `${productivity}%`}</div><p className="small-row">{productivity == null ? dailyStatsDisplay.message : "Focus time / classified tracked activity; not productivity"}</p></div>
                </section>
                <section className="content-grid" style={{ marginTop: "18px" }}>
                  <div className="card">
                    <p className="card-label">OBSERVED APPLICATION USAGE</p>
                    {distractionDnaError ? (
                      <p style={{ marginTop: "10px" }}>Historical application usage is temporarily unavailable.</p>
                    ) : !distractionDna ? (
                      <p style={{ marginTop: "10px" }}>Loading observed application usage...</p>
                    ) : distractionDna.application_usage?.available ? (
                      <>
                        <p style={{ marginTop: "8px", fontSize: "10px", color: "#818b9b" }}>
                          {distractionDna.application_usage.record_count} valid activity records · {formatShortDuration(distractionDna.application_usage.total_observed_seconds)} observed
                        </p>
                        {distractionDna.application_usage.applications.slice(0, 8).map((item) => (
                          <div key={item.process} style={{ display: "grid", gridTemplateColumns: "minmax(70px, 1fr) auto", gap: "8px", padding: "8px 0", borderBottom: "1px solid #1d242d", fontSize: "10px" }}>
                            <strong style={{ color: "#c6ccd5", overflowWrap: "anywhere" }}>{item.process}</strong>
                            <span style={{ color: "#818b9b", textAlign: "right" }}>{formatShortDuration(item.observed_seconds)}</span>
                            <small style={{ gridColumn: "1 / -1", color: "#687383" }}>
                              Focused {formatShortDuration(item.focused_seconds)} · distraction-classified {formatShortDuration(item.distracted_seconds)} · neutral {formatShortDuration(item.neutral_seconds)}
                            </small>
                          </div>
                        ))}
                        <p style={{ marginTop: "9px", fontSize: "9px", color: "#687383" }}>{distractionDna.application_usage.note}</p>
                      </>
                    ) : (
                      <p style={{ marginTop: "10px" }}>{distractionDna.application_usage?.message || "No valid application usage is available yet."}</p>
                    )}
                  </div>
                  <div className="card">
                    <p className="card-label">TIME-OF-DAY OBSERVATIONS</p>
                    {distractionDnaError ? (
                      <p style={{ marginTop: "10px" }}>Historical time patterns are temporarily unavailable.</p>
                    ) : !distractionDna ? (
                      <p style={{ marginTop: "10px" }}>Loading time-of-day observations...</p>
                    ) : (
                      <>
                        <p style={{ marginTop: "8px", fontSize: "9px", color: "#687383" }}>
                          Tracked distraction share is compared with your overall classified history. It describes recorded app classifications, not productivity.
                        </p>
                        {(distractionDna.trends.time_of_day_patterns?.buckets || []).map((bucket) => (
                          <div key={bucket.time_of_day} style={{ display: "flex", justifyContent: "space-between", gap: "10px", padding: "8px 0", borderBottom: "1px solid #1d242d", fontSize: "10px" }}>
                            <strong style={{ color: "#c6ccd5", textTransform: "capitalize" }}>{bucket.time_of_day}</strong>
                            <span style={{ color: bucket.available ? "#aeb5bf" : "#687383", textAlign: "right" }}>
                              {bucket.available
                                ? `${Math.round(bucket.tracked_distraction_share * 100)}% · ${bucket.comparison_to_observed_average.replaceAll("_", " ")}`
                                : `Not enough data · ${bucket.observed_days} days · ${formatShortDuration(bucket.classified_exposure_seconds)}`}
                            </span>
                          </div>
                        ))}
                        <p style={{ marginTop: "9px", fontSize: "9px", color: "#687383" }}>
                          {distractionDna.trends.time_of_day_patterns?.message || distractionDna.trends.time_of_day_patterns?.time_basis}
                        </p>
                      </>
                    )}
                  </div>
                </section>
                <section className="baseline-section" style={{ marginTop: "18px" }}>
                  <div className="card">
                    <p className="card-label">ACTIVITY DURING RECORDED FOCUS SESSIONS</p>
                    {distractionDnaError ? (
                      <p style={{ marginTop: "10px" }}>Session comparison is temporarily unavailable.</p>
                    ) : !distractionDna ? (
                      <p style={{ marginTop: "10px" }}>Loading session comparison...</p>
                    ) : (() => {
                      const comparisonData = distractionDna.focus.session_comparison;
                      if (!comparisonData) {
                        return <p style={{ marginTop: "10px" }}>Session comparison is not available.</p>;
                      }
                      if (!comparisonData.available) {
                        return <>
                          <p style={{ marginTop: "10px" }}>{comparisonData.message}</p>
                          <p style={{ marginTop: "7px", fontSize: "9px", color: "#687383" }}>
                            {comparisonData.manual_focus_sessions.sessions_with_observed_classified_activity} finalized focus sessions currently have classified activity to compare.
                          </p>
                        </>;
                      }
                      return <>
                        <p style={{ marginTop: "10px" }}>
                          Tracked focus share during recorded focus sessions: {Math.round(comparisonData.manual_focus_sessions.tracked_focus_share * 100)}% ({comparisonData.manual_focus_sessions.sessions_with_observed_classified_activity} sessions observed).
                        </p>
                        <p style={{ marginTop: "7px" }}>
                          Outside those sessions: {Math.round(comparisonData.outside_recorded_focus_sessions.tracked_focus_share * 100)}%.
                        </p>
                        <p style={{ marginTop: "7px", fontSize: "9px", color: "#687383" }}>
                          {comparisonData.definition} The outside period can include breaks and unstructured activity; this comparison does not show that sessions caused a change.
                        </p>
                      </>;
                    })()}
                  </div>
                </section>
                <section className="content-grid" style={{ marginTop: "18px" }}>
                  <div className="card">
                    <p className="card-label">AUTOMATIC SESSION STATISTICS</p>
                    <h3>{sessionStats.focus_session_count} focused · {sessionStats.distraction_session_count} distracted</h3>
                    <p style={{ marginTop: "10px" }}>Neutral sessions: {sessionStats.neutral_session_count}</p>
                    <p style={{ marginTop: "6px" }}>Longest focus session: {sessionStats.longest_focus_session ? formatShortDuration(sessionStats.longest_focus_session.duration_seconds) : "No recorded session"}</p>
                  </div>
                  <div className="card">
                    <p className="card-label">PERSONAL BASELINE</p>
                    {baseline.data_available ? <>
                      <h3>{baseline.total_sessions} historical sessions</h3>
                      <p style={{ marginTop: "10px" }}>Average focus session: {formatShortDuration(baseline.average_focus_session)}</p>
                      <p style={{ marginTop: "6px" }}>Average distraction session: {formatShortDuration(baseline.average_distraction_session)}</p>
                      <p style={{ marginTop: "6px" }}>Tracked focus time: {formatShortDuration(baseline.total_focus_time)}</p>
                    </> : <p style={{ marginTop: "10px" }}>FocusAI needs more recorded activity to calculate your personal baseline.</p>}
                  </div>
                </section>
                <section className="baseline-section" style={{ marginTop: "18px" }}>
                  <div className="card personal-baseline">
                    <div className="section-heading"><div><p className="card-label">RECENT AUTOMATIC SESSIONS</p><h3>Recorded activity timeline</h3></div></div>
                    {timelineSessions.length > 0 ? timelineSessions.slice().reverse().slice(0, 10).map((session, index) => (
                      <div key={`${session.id}-analytics-${index}`} style={{ display: "flex", justifyContent: "space-between", gap: "12px", padding: "9px 0", borderBottom: "1px solid #1d242d", fontSize: "10px" }}>
                        <span>{formatSessionTime(session.start_time)} · {(session.state || "neutral").replace(/_/g, " ")} · {session.apps?.join(", ") || "Unknown activity"}</span>
                        <strong>{formatShortDuration(session.duration_seconds)}</strong>
                      </div>
                    )) : <p style={{ marginTop: "10px" }}>No recent automatic sessions are available yet.</p>}
                  </div>
                </section>
              </>
            )}

            {activePage === "AI Insights" && (
              <>
                <section className="content-grid">
                  <div className="card ai-card">
                    <p className="card-label">CURRENT FOCUSAI REASONING</p>
                    <h3>{liveAssessment.isFresh ? (liveAssessment.reasoning?.summary || "Detailed reasoning is unavailable.") : liveAssessment.message}</h3>
                    {liveAssessment.isFresh && liveAssessment.reasoning?.confidence_level && <p style={{ marginTop: "8px" }}>Evidence strength: {liveAssessment.reasoning.confidence_level}</p>}
                    {liveAssessment.isFresh && (liveAssessment.reasoning?.reasons || []).map((reason, index) => <p key={`reason-${index}`} style={{ marginTop: "8px" }}>• {reason}</p>)}
                  </div>
                  <div className="card">
                    <p className="card-label">BEHAVIOR & DISTRACTION</p>
                    {liveAssessment.isFresh ? <>
                      <h3>{(behavior.pattern || "normal").replace(/_/g, " ")}</h3>
                      <p style={{ marginTop: "8px" }}>Distraction intensity: {distraction.level || "none"} · score {distraction.score ?? 0}</p>
                      <p style={{ marginTop: "8px" }}>{comparison.summary}</p>
                      {(behavior.reasons || []).map((reason, index) => <p key={`behavior-${index}`} style={{ marginTop: "6px" }}>• {reason}</p>)}
                    </> : <p style={{ marginTop: "8px" }}>Current behavior signals are hidden until monitoring provides a fresh snapshot.</p>}
                  </div>
                </section>
                <section className="content-grid" style={{ marginTop: "18px" }}>
                  <div className="card">
                    <p className="card-label">PREDICTIVE FOCUS · HISTORICAL</p>
                    {predictiveFocusError ? <p>Predictive Focus is temporarily unavailable.</p> : <>
                      <h3>{predictiveFocus?.summary || "Loading historical prediction data."}</h3>
                      {predictiveFocus?.risk_score != null && <p style={{ marginTop: "8px" }}>Evidence score: {predictiveFocus.risk_score}/100 · {predictiveFocus.confidence_level} confidence</p>}
                      {(predictiveFocus?.reasons || []).slice(0, 3).map((reason, index) => <p key={`prediction-${index}`} style={{ marginTop: "6px" }}>• {reason}</p>)}
                    </>}
                  </div>
                  <div className="card">
                    <p className="card-label">INTERVENTION & DISTRACTION DNA</p>
                    <h3>{!liveAssessment.isFresh ? liveAssessment.message : interventionError ? "Intervention data is temporarily unavailable." : intervention?.should_intervene ? intervention.message : intervention?.status === "insufficient_evidence" ? "FocusAI needs clearer evidence before recommending an action." : "No current recommendation"}</h3>
                    {liveAssessment.isFresh && intervention?.should_intervene && <p style={{ marginTop: "8px" }}>{intervention.reason}</p>}
                    <p style={{ marginTop: "8px" }}>{distractionDnaError ? "Distraction DNA is temporarily unavailable." : distractionDna?.available ? `${distractionDna.distraction?.episode_count ?? 0} historical distraction episodes analyzed.` : "Distraction DNA history is loading or insufficient."}</p>
                  </div>
                </section>
              </>
            )}

            {activePage === "Activity" && (
              <>
                <section className="content-grid">
                  <div className="card activity-card">
                    <div className="section-heading"><div><p className="card-label">CURRENT ACTIVITY</p><h3>{liveAssessment.isFresh ? activity.process : liveAssessment.label}</h3></div><div className="active-badge"><span />{liveAssessment.status.replace(/_/g, " ").toUpperCase()}</div></div>
                    {liveAssessment.isFresh ? <>
                      <p style={{ marginTop: "12px" }}>{activity.title}</p>
                      <div className="stats-grid" style={{ marginTop: "18px" }}>
                        <div><p className="card-label">FOCUS STATE</p><strong>{liveAssessment.label}</strong></div>
                        <div><p className="card-label">STATE DURATION</p><strong>{formatShortDuration(activity.session_duration)}</strong></div>
                        <div><p className="card-label">IDLE TIME</p><strong>{formatShortDuration(activity.idle_seconds)}</strong></div>
                      </div>
                    </> : <p style={{ marginTop: "12px" }}>{liveAssessment.message}</p>}
                  </div>
                  <div className="card">
                    <p className="card-label">ACTIVITY METADATA</p>
                    <h3>{liveAssessment.isFresh ? `${activity.focus_score}/100 focus score` : "Live metadata unavailable"}</h3>
                    {liveAssessment.isFresh && <>
                      <p style={{ marginTop: "10px" }}>Keyboard activity events: {activity.keyboard_count ?? 0}</p>
                      <p style={{ marginTop: "6px" }}>Mouse activity events: {activity.mouse_count ?? 0}</p>
                      <p style={{ marginTop: "6px" }}>Confirmed app switches: {activity.app_switch_count ?? 0}</p>
                    </>}
                    <p style={{ marginTop: "10px", fontSize: "9px" }}>Activity metadata only; raw keyboard or mouse content is not collected.</p>
                  </div>
                </section>
                <section className="baseline-section" style={{ marginTop: "18px" }}>
                  <div className="card personal-baseline">
                    <div className="section-heading"><div><p className="card-label">AUTOMATIC ACTIVITY</p><h3>Recent classified sessions</h3></div></div>
                    {timelineSessions.length > 0 ? timelineSessions.slice().reverse().slice(0, 10).map((session, index) => (
                      <div key={`${session.id}-activity-${index}`} style={{ display: "flex", justifyContent: "space-between", gap: "12px", padding: "9px 0", borderBottom: "1px solid #1d242d", fontSize: "10px" }}>
                        <span>{formatSessionTime(session.start_time)} · {(session.state || "neutral").replace(/_/g, " ")} · {session.apps?.join(", ") || "Unknown activity"}</span>
                        <strong>{formatShortDuration(session.duration_seconds)}</strong>
                      </div>
                    )) : <p style={{ marginTop: "10px" }}>No recent automatic activity is available yet.</p>}
                  </div>
                </section>
              </>
            )}

            {activePage === "Settings" && (
              <section className="content-grid privacy-settings">
                <div className="card">
                  <div className="section-heading">
                    <div><p className="card-label">MONITORING CONTROL</p><h3>Automatic activity monitoring</h3></div>
                    <div className="baseline-status">{privacyLoading ? "LOADING" : privacyError ? "UNAVAILABLE" : privacySettings.monitoring_enabled ? "MONITORING" : "PAUSED"}</div>
                  </div>
                  <p style={{ marginTop: "10px" }} role="status">
                    {privacyError
                      ? "FocusAI could not confirm the monitoring state. This does not mean monitoring is paused."
                      : privacySettings.monitoring_enabled
                      ? "FocusAI is collecting foreground app and window metadata plus keyboard/mouse activity counts. FocusAI is online."
                      : "Monitoring is paused. FocusAI is still available; no new activity or input metadata is being collected."}
                  </p>
                  <button
                    className="break-button"
                    type="button"
                    style={{ marginTop: "16px" }}
                    disabled={privacyLoading || privacySaving || Boolean(privacyError)}
                    onClick={() => setMonitoring(!privacySettings.monitoring_enabled)}
                  >
                    {privacySaving ? "Updating..." : privacySettings.monitoring_enabled ? "Pause Monitoring" : "Resume Monitoring"}
                  </button>
                  {privacyError && <button className="break-button" type="button" style={{ marginLeft: "8px", marginTop: "16px" }} disabled={privacyLoading || privacySaving} onClick={retryPrivacySettings}>Retry status</button>}
                  <p style={{ marginTop: "10px", fontSize: "10px" }}>Pausing stops activity collection and input metadata listeners. Existing Focus Session timers continue; automatic observation metrics have a gap while paused. Existing history is kept.</p>
                </div>

                <div className="card">
                  <div className="section-heading"><div><p className="card-label">PRIVACY & DATA</p><h3>What FocusAI stores</h3></div><div className="baseline-status">LOCAL ONLY</div></div>
                  <ul className="privacy-list">
                    <li>Foreground process and window title, activity timestamps, and duration are stored in the local SQLite database under your Windows app-data folder.</li>
                    <li>Keyboard and mouse activity is stored as event counts and idle timing only. Typed characters and raw keystrokes are not recorded.</li>
                    <li>Voice transcripts are sent to the local backend only after you choose Analyze Voice; transcripts are not saved. Only a short-lived structured voice signal is kept in backend memory.</li>
                    <li>The optional Chrome extension sends the active tab URL to the local backend for normalization. Only its domain and classification stay in memory temporarily; the API does not return the domain.</li>
                    <li>Focus session records are stored separately from automatic activity history.</li>
                  </ul>

                  <div className="privacy-controls">
                    <label htmlFor="activity-retention">Keep automatic activity history for</label>
                    <select
                      id="activity-retention"
                      value={privacySettings.activity_retention_days}
                      disabled={privacyLoading || privacySaving}
                      onChange={(event) => updatePrivacyPreferences({ activity_retention_days: Number(event.target.value) })}
                    >
                      {(privacySettings.retention_options_days || [30, 90, 180, 365]).map((days) => <option key={days} value={days}>{days} days</option>)}
                    </select>
                    <p className="privacy-help">Default: 90 days. Cleanup removes only closed automatic activity records older than this period, at startup and daily while FocusAI is running (including when monitoring is paused). Focus Session records are not affected.</p>
                  </div>

                  <div className="privacy-controls">
                    <label>Default focus session length</label>
                    <div className="privacy-duration-options">
                      {[25, 45, 60].map((minutes) => <button key={minutes} type="button" aria-pressed={selectedFocusMinutes === minutes} className="break-button" style={{ flex: 1, borderColor: selectedFocusMinutes === minutes ? "#73e6a1" : undefined }} disabled={privacyLoading || privacySaving} onClick={() => selectFocusDuration(minutes)}>{minutes} minutes</button>)}
                    </div>
                  </div>

                  <div className="privacy-controls">
                    <label>Delete automatic activity history</label>
                    <p className="privacy-help">This permanently removes activity_log records. User-controlled Focus Session and break records remain.</p>
                    <button className="break-button privacy-delete-button" type="button" disabled={privacyLoading || privacySaving} onClick={deleteActivityHistory}>
                      <Trash2 size={14} style={{ marginRight: "7px", verticalAlign: "middle" }} />
                      Delete Activity History
                    </button>
                  </div>
                  <div className="privacy-controls">
                    <label htmlFor="export-my-data">Export stored FocusAI data</label>
                    <p className="privacy-help">
                      Downloads a local JSON file containing stored automatic activity records (process name, timestamps, and duration) and focus/break session history with saved measurements. Window titles, voice transcripts/audio, browser context, recommendation state, and database details are excluded. Missing measurements remain unavailable in the export.
                    </p>
                    <button
                      id="export-my-data"
                      className="break-button"
                      type="button"
                      disabled={exportLoading}
                      onClick={exportMyData}
                    >
                      <Download size={14} style={{ marginRight: "7px", verticalAlign: "middle" }} />
                      {exportLoading ? "Preparing export..." : "Export My Data"}
                    </button>
                    {exportMessage && <p className="privacy-message" role="status">{exportMessage}</p>}
                    {exportError && <p className="privacy-error" role="alert">{exportError}</p>}
                  </div>
                  {privacyMessage && <p className="privacy-message" role="status">{privacyMessage}</p>}
                  {privacyError && <p className="privacy-error" role="alert">{privacyError}</p>}
                  {privacyLoading && <p className="privacy-help" role="status">Loading privacy settings...</p>}
                </div>
              </section>
            )}

            {activePage === "Voice" && (
              <section className="content-grid">
                <div className="card">
                  <div className="section-heading">
                    <div>
                      <p className="card-label">VOICE RECOGNITION FOUNDATION</p>
                      <h3>Microphone status</h3>
                    </div>
                    <div className="baseline-status">
                      {voiceListening
                        ? "LISTENING"
                        : voiceStatus === "starting"
                          ? "STARTING"
                          : voiceSupported
                            ? "READY"
                            : "UNSUPPORTED"}
                    </div>
                  </div>

                  <p style={{ marginTop: "12px" }}>
                    {!voiceSupported
                      ? "Speech recognition is not supported in this browser. Open FocusAI in Chrome or Edge to use voice recognition."
                      : voiceStatus === "starting"
                        ? "Starting microphone..."
                        : voiceStatus === "listening"
                          ? "Listening..."
                          : voiceStatus === "transcribing"
                            ? "Listening and transcribing..."
                            : voiceStatus === "ended"
                              ? "Recognition ended. Press Start Listening to begin again."
                              : voiceStatus === "error"
                                ? voiceError
                                : "Voice recognition is ready."}
                  </p>

                  {voiceSupported && voiceMode && (
                    <p style={{ marginTop: "8px", fontSize: "10px", color: "#8993a3" }}>
                      {voiceMode === "local"
                        ? "Mode: On-device speech recognition (falls back to standard browser recognition if unavailable)."
                        : "Mode: Standard browser speech recognition (on-device pack unavailable; audio may be processed by your browser's speech service)."}
                    </p>
                  )}

                  <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "18px" }}>
                    <button
                      className="break-button"
                      type="button"
                      onClick={startVoiceRecognition}
                      disabled={!voiceSupported || voiceListening || voiceStatus === "starting"}
                    >
                      <Mic size={15} style={{ marginRight: "7px", verticalAlign: "middle" }} />
                      Start Listening
                    </button>
                    <button
                      className="break-button"
                      type="button"
                      onClick={stopVoiceRecognition}
                      disabled={!voiceListening && voiceStatus !== "starting"}
                    >
                      <MicOff size={15} style={{ marginRight: "7px", verticalAlign: "middle" }} />
                      Stop Listening
                    </button>
                    <button
                      className="break-button"
                      type="button"
                      onClick={clearVoiceTranscript}
                      disabled={voiceTranscript.length === 0 && !voiceInterimTranscript}
                    >
                      <Trash2 size={15} style={{ marginRight: "7px", verticalAlign: "middle" }} />
                      Clear Transcript
                    </button>
                    <button
                      className="break-button"
                      type="button"
                      onClick={analyzeVoiceTranscript}
                      disabled={voiceTranscript.length === 0 || voiceAnalysisLoading}
                    >
                      {voiceAnalysisLoading ? "Analyzing..." : "Analyze Voice"}
                    </button>
                  </div>

                  {voiceError && voiceSupported && voiceStatus !== "error" && (
                    <p className="warning" role="alert" style={{ marginTop: "12px" }}>
                      {voiceError}
                    </p>
                  )}

                  <div
                    aria-live="polite"
                    style={{
                      minHeight: "150px",
                      marginTop: "18px",
                      padding: "14px",
                      border: "1px solid #202733",
                      borderRadius: "10px",
                      background: "#0d1218",
                    }}
                  >
                    <p className="card-label">TRANSCRIPT · THIS SESSION ONLY</p>
                    {voiceTranscript.length === 0 && !voiceInterimTranscript ? (
                      <p style={{ marginTop: "12px", color: "#778295" }}>
                        Final transcript text will appear here while you are listening.
                      </p>
                    ) : (
                      <>
                        {voiceTranscript.map((entry, index) => (
                          <p key={`${entry.timestamp}-${index}`} style={{ marginTop: "10px" }}>
                            {entry.text}
                          </p>
                        ))}
                        {voiceInterimTranscript && (
                          <p style={{ marginTop: "10px", color: "#778295", fontStyle: "italic" }}>
                            {voiceInterimTranscript}
                          </p>
                        )}
                      </>
                    )}
                  </div>

                  <p style={{ marginTop: "14px", fontSize: "10px", lineHeight: 1.6, color: "#8993a3" }}>
                    Voice recognition is user-controlled. FocusAI only listens after you press Start Listening and does not save raw microphone audio. On-device recognition is preferred when available; if this browser or language pack does not support local processing, FocusAI falls back to standard browser speech recognition, which may use your browser&apos;s cloud speech service.
                  </p>
                </div>
                <div className="card ai-card">
                  <p className="card-label">VOICE ANALYSIS</p>
                  {voiceAnalysisError ? (
                    <p className="warning" role="alert">{voiceAnalysisError}</p>
                  ) : voiceAnalysis ? (
                    <>
                      <div className="section-heading" style={{ marginTop: "10px" }}>
                        <h3>{voiceAnalysis.label}</h3>
                        <div className="baseline-status">
                          {voiceAnalysis.confidence}% match strength
                        </div>
                      </div>
                      <p style={{ marginTop: "10px" }}>{voiceAnalysis.summary}</p>
                      <p style={{ marginTop: "6px", fontSize: "9px", color: "#8993a3" }}>
                        Deterministic text-context estimate; confidence is not a probability.
                      </p>
                      {voiceAnalysis.reasons?.length > 0 && (
                        <div style={{ marginTop: "10px" }}>
                          {voiceAnalysis.reasons.map((reason, index) => (
                            <p key={`voice-reason-${index}`} style={{ marginTop: "6px" }}>• {reason}</p>
                          ))}
                        </div>
                      )}
                    </>
                  ) : (
                    <p style={{ marginTop: "10px" }}>
                      Select Analyze Voice to classify the final transcript. Voice context does not affect focus scores or interventions.
                    </p>
                  )}
                </div>
              </section>
            )}
          </>
        )}

      </main>

    </div>
  );
}

export default App;
