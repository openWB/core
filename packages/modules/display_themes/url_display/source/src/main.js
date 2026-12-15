import mqtt from "mqtt";
import "./style.css";
import { validateTarget } from "./validateUrl.js";

const THEME_TOPIC_NAME = "openWB/optional/int_display/theme";
const MESSAGE_TIMEOUT_MS = 20000;
const messageElement = document.getElementById("message");
let messageTimeoutHandle;
let hasProcessedValidUrl = false;
let targetFrame = null;
let allowedOrigin = null;

function setStatus(message) {
  if (messageElement) {
    messageElement.textContent = message;
  }
}

function parseThemePayload(payload) {
  try {
    return JSON.parse(payload.toString());
  } catch {
    setStatus("Fehler beim Lesen der Konfiguration.");
    return null;
  }
}

// Die CSP lässt sich nach dem Setzen nicht mehr lockern. Ein anderes Ziel braucht deshalb eine frische Seite.
function showTarget(url) {
  if (allowedOrigin && allowedOrigin !== url.origin) {
    window.location.reload();
    return;
  }
  if (!allowedOrigin) {
    // Der Browser blockiert damit auch Weiterleitungen des Ziels auf eine andere Adresse
    const policy = document.createElement("meta");
    policy.httpEquiv = "Content-Security-Policy";
    policy.content = `frame-src ${url.origin}`;
    document.head.appendChild(policy);
    allowedOrigin = url.origin;
  }
  if (!targetFrame) {
    targetFrame = document.createElement("iframe");
    targetFrame.id = "target";
    // keine Navigation des übergeordneten Fensters, keine Popups
    targetFrame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
    document.body.appendChild(targetFrame);
  }
  if (targetFrame.src !== url.href) {
    targetFrame.src = url.href;
  }
}

function hideTarget() {
  if (targetFrame) {
    targetFrame.remove();
    targetFrame = null;
  }
}

function startMessageTimeout() {
  clearTimeout(messageTimeoutHandle);
  messageTimeoutHandle = setTimeout(() => {
    if (!hasProcessedValidUrl) {
      setStatus("Warte auf gültige URL-Konfiguration...");
    }
  }, MESSAGE_TIMEOUT_MS);
}

function createClient() {
  const protocol = location.protocol === "https:" ? "wss" : "ws";
  const port = parseInt(location.port, 10) || (location.protocol === "https:" ? 443 : 80);
  const connectUrl = `${protocol}://${location.hostname}:${port}/ws`;

  return mqtt.connect(connectUrl, {
    connectTimeout: 4000,
    reconnectPeriod: 4000,
    clean: false,
    clientId: Math.random().toString(36).replace(/[^a-z]+/g, "").substring(0, 8),
  });
}

const client = createClient();

client.on("connect", () => {
  setStatus("Verbunden. Lade Konfiguration...");
  client.subscribe(THEME_TOPIC_NAME, { qos: 0 });
  startMessageTimeout();
});

client.on("reconnect", () => {
  setStatus("MQTT-Verbindung verloren. Verbinde erneut...");
});

client.on("close", () => {
  if (!client.connected) {
    setStatus("MQTT-Verbindung geschlossen. Verbinde erneut...");
  }
});

client.on("error", () => {
  setStatus("MQTT-Verbindungsfehler. Versuche erneut...");
});

client.on("message", (topic, payload) => {
  if (topic !== THEME_TOPIC_NAME) {
    return;
  }

  const theme = parseThemePayload(payload);
  if (!theme || !theme.configuration) {
    setStatus("Fehler: Keine URL in der Theme-Konfiguration gefunden.");
    hasProcessedValidUrl = false;
    startMessageTimeout();
    return;
  }

  const { url, error } = validateTarget(theme.configuration.url);
  if (!url) {
    setStatus(`Fehler: ${error}`);
    hideTarget();
    hasProcessedValidUrl = false;
    startMessageTimeout();
    return;
  }

  hasProcessedValidUrl = true;
  clearTimeout(messageTimeoutHandle);
  setStatus(`Lade ${url.host}`);
  showTarget(url);
});
