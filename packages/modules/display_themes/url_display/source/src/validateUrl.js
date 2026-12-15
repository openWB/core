const VALID_PROTOCOLS = new Set(["http:", "https:"]);

// erlaubte Zielnetze: [Netzadresse, Präfixlänge]
const ALLOWED_IPV4_NETWORKS = [
  [[10, 0, 0, 0], 8],
  [[172, 16, 0, 0], 12],
  [[192, 168, 0, 0], 16],
  [[127, 0, 0, 0], 8],
  [[169, 254, 0, 0], 16],
];

function ipv4ToNumber(octets) {
  return ((octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]) >>> 0;
}

function isAllowedIpv4(octets) {
  const address = ipv4ToNumber(octets);
  return ALLOWED_IPV4_NETWORKS.some(([network, prefix]) => {
    const mask = prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0;
    return (address & mask) === (ipv4ToNumber(network) & mask);
  });
}

// Erwartet die vom URL-Parser normalisierte Schreibweise ohne eckige Klammern (nur Hex-Gruppen, ggf. "::").
function parseIpv6(text) {
  const halves = text.split("::");
  if (halves.length > 2) {
    return null;
  }
  const parseGroups = (part) => (part === "" ? [] : part.split(":"));
  const head = parseGroups(halves[0]);
  const tail = halves.length === 2 ? parseGroups(halves[1]) : [];
  if (halves.length === 1 && head.length !== 8) {
    return null;
  }
  const missing = 8 - head.length - tail.length;
  if (missing < 0 || (halves.length === 2 && missing < 1)) {
    return null;
  }
  const groups = [...head, ...new Array(halves.length === 2 ? missing : 0).fill("0"), ...tail];
  if (groups.length !== 8 || !groups.every((group) => /^[0-9a-f]{1,4}$/i.test(group))) {
    return null;
  }
  return groups.map((group) => parseInt(group, 16));
}

function isAllowedIpv6(groups) {
  const isLoopback = groups.slice(0, 7).every((group) => group === 0) && groups[7] === 1;
  const isUniqueLocal = (groups[0] & 0xfe00) === 0xfc00;
  const isLinkLocal = (groups[0] & 0xffc0) === 0xfe80;
  // IPv4-mapped (::ffff:a.b.c.d): die enthaltene IPv4-Adresse prüfen
  const isMapped = groups.slice(0, 5).every((group) => group === 0) && groups[5] === 0xffff;
  if (isMapped) {
    return isAllowedIpv4([groups[6] >> 8, groups[6] & 0xff, groups[7] >> 8, groups[7] & 0xff]);
  }
  return isLoopback || isUniqueLocal || isLinkLocal;
}

/**
 * Prüft das Ziel der Display-Konfiguration. Zulässig sind nur IP-Adressen (keine Hostnamen) aus lokalen Netzen.
 * Gibt { url } mit dem URL-Objekt zurück oder { error } mit einer Meldung ohne Pfad und Query.
 */
export function validateTarget(inputUrl) {
  const trimmedUrl = typeof inputUrl === "string" ? inputUrl.trim() : "";
  if (!trimmedUrl) {
    return { error: "Keine URL in der Theme-Konfiguration gefunden." };
  }
  const candidate = /^[a-z][a-z0-9+.-]*:\/\//i.test(trimmedUrl) ? trimmedUrl : `http://${trimmedUrl}`;

  let url;
  try {
    url = new URL(candidate);
  } catch {
    return { error: "Ungültige URL in der Konfiguration." };
  }
  if (!VALID_PROTOCOLS.has(url.protocol)) {
    return { error: "Nur http:// und https:// URLs sind erlaubt." };
  }
  if (url.username || url.password) {
    return { error: "Die URL darf keine Zugangsdaten enthalten." };
  }

  const ipv6Match = url.hostname.match(/^\[(.+)\]$/);
  if (ipv6Match) {
    const groups = parseIpv6(ipv6Match[1]);
    if (!groups || !isAllowedIpv6(groups)) {
      return { error: `Die Adresse ${url.hostname} liegt nicht im lokalen Netzwerk.` };
    }
    return { url };
  }

  const ipv4Match = url.hostname.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (!ipv4Match) {
    return { error: "Bitte eine IP-Adresse angeben, Hostnamen werden nicht unterstützt." };
  }
  const octets = ipv4Match.slice(1).map(Number);
  if (octets.some((octet) => octet > 255) || !isAllowedIpv4(octets)) {
    return { error: `Die Adresse ${url.hostname} liegt nicht im lokalen Netzwerk.` };
  }
  return { url };
}
