<?php
// Porsche Connect Login-Endpoint fuer die openWB-Einstellungen.
// Durchlaeuft den Auth0-Login (Identifier-First: E-Mail -> Passwort -> Resume -> Token)
// und liefert access_token/refresh_token an die UI zurueck (die UI speichert sie in der
// Fahrzeug-Config). Analog zu bmw_cardata, aber E-Mail/Passwort statt Device-Code.
// Verlangt Auth0 ein Captcha, wird das Bild an die UI zurueckgegeben; der Folge-Aufruf
// schickt die Loesung + sid.

header('Content-Type: application/json');

const AUTH = 'identity.porsche.com';
const CLIENT_ID = 'XhygisuebbrqQ80byOuU5VncxLIm8E6H';
// Porsche hat im Nov. 2026 "my-porsche-app://auth0/callback" aus den erlaubten Callbacks
// entfernt (/authorize -> 403). Die My-Porsche-App nutzt seitdem diesen App-Link.
const REDIRECT = 'https://security.porsche.com/auth/en-GB/app/callback';
const AUDIENCE = 'https://api.porsche.com';
const SCOPE = 'openid profile email offline_access mbb ssodb badge vin dealers cars '
    . 'charging manageCharging plugAndCharge climatisation manageClimatisation '
    . 'pid:user_profile.porscheid:read pid:user_profile.name:read '
    . 'pid:user_profile.vehicles:read pid:user_profile.emails:read '
    . 'pid:user_profile.locale:read';
const PASSKEY_ENROLLMENT_PATH = '/u/passkey-enrollment';
const MAX_RESUME_REDIRECTS = 10;
const TOTAL_TIMEOUT = 60; // Sekunden fuer den gesamten Anmeldevorgang

$deadline = microtime(true) + TOTAL_TIMEOUT;

function out($arr)
{
    echo json_encode($arr);
    exit;
}
function fail($msg)
{
    out(['status' => 'error', 'message' => $msg]);
}
function b64url($bin)
{
    return rtrim(strtr(base64_encode($bin), '+/', '-_'), '=');
}

// Auth0 bettet den Seitenkontext (inkl. Captcha) als base64-JSON in atob("...") ein.
function login_context($html)
{
    if (!preg_match('#atob\(\s*["\']([A-Za-z0-9+/=]+)["\']#', (string)$html, $m)) {
        return null;
    }
    $json = base64_decode($m[1], true);
    $ctx = ($json === false) ? null : json_decode($json, true);
    return is_array($ctx) ? $ctx : null;
}

// Liefert das Captcha-Bild (data-URI, i. d. R. image/svg+xml) oder null.
function captcha_image($html)
{
    $ctx = login_context($html);
    $img = $ctx['screen']['captcha']['image'] ?? null;
    if (is_string($img) && strpos($img, 'data:image/') === 0) {
        return $img;
    }
    // Fallback: klassische Loginseite mit <img alt="captcha" src="data:image/...">
    if (preg_match('#<img[^>]*alt=["\']captcha["\'][^>]*src=["\'](data:image/[^"\']+)["\']#i', (string)$html, $m)
        || preg_match('#<img[^>]*src=["\'](data:image/[^"\']+)["\'][^>]*alt=["\']captcha["\']#i', (string)$html, $m)
        || preg_match('#(data:image/svg\+xml;base64,[A-Za-z0-9+/=]+)#', (string)$html, $m)) {
        return $m[1];
    }
    return null;
}

// Loest einen Location-Verweis gegen die aktuelle URL auf (RFC 3986, Abschnitt 5.2).
function absolute_url($base, $location)
{
    $location = trim($location);
    if ($location === '') {
        return $base;
    }
    if (preg_match('#^[a-z][a-z0-9+.-]*:#i', $location)) {
        return $location; // bereits absolut
    }
    $b = parse_url($base);
    $origin = $b['scheme'] . '://' . $b['host'] . (isset($b['port']) ? ':' . $b['port'] : '');
    $basePath = $b['path'] ?? '/';
    if (strpos($location, '//') === 0) {
        return $b['scheme'] . ':' . $location;
    }
    if ($location[0] === '?') {
        return $origin . $basePath . $location;
    }
    if ($location[0] === '#') {
        return $origin . $basePath . (isset($b['query']) ? '?' . $b['query'] : '') . $location;
    }
    $cut = strcspn($location, '?#');
    $path = substr($location, 0, $cut);
    $rest = substr($location, $cut);
    if ($path[0] !== '/') {
        $path = substr($basePath, 0, strrpos($basePath, '/') + 1) . $path;
    }
    $segments = [];
    foreach (explode('/', $path) as $seg) {
        if ($seg === '..') {
            if (count($segments) > 1) {
                array_pop($segments);
            }
        } elseif ($seg !== '.') {
            $segments[] = $seg;
        }
    }
    $last = substr($path, strrpos($path, '/') + 1);
    $path = implode('/', $segments) . (($last === '.' || $last === '..') ? '/' : '');
    return $origin . $path . $rest;
}

$in = json_decode(file_get_contents('php://input'), true);
if (!is_array($in)) {
    http_response_code(400);
    fail('Ungueltige Anfrage.');
}
$email = trim((string)($in['email'] ?? ''));
$password = (string)($in['password'] ?? '');
$captcha = trim((string)($in['captcha'] ?? ''));
$sid = preg_replace('/[^a-f0-9]/', '', (string)($in['sid'] ?? ''));

if ($email === '' || $password === '') {
    fail('E-Mail und Passwort noetig.');
}

$jarDir = sys_get_temp_dir() . '/porsche_auth';
if (!is_dir($jarDir)) {
    @mkdir($jarDir, 0700, true);
}
// alte Sessions (>10 min) aufraeumen
foreach ((array)glob("$jarDir/*") as $f) {
    if (is_file($f) && (time() - filemtime($f)) > 600) {
        @unlink($f);
    }
}
if ($sid === '') {
    $sid = bin2hex(random_bytes(16));
}
$jar = "$jarDir/$sid.cookies";
$statefile = "$jarDir/$sid.state";

// Pro Anmeldesitzung nur ein Request gleichzeitig (z. B. Doppelklick beim Captcha), sonst
// wuerden zwei Requests denselben state und dieselben Cookies gegeneinander veraendern.
$lock = @fopen("$jarDir/$sid.lock", 'c');
if ($lock === false || !flock($lock, LOCK_EX | LOCK_NB)) {
    out(['status' => 'busy', 'message' => 'Die Anmeldung laeuft bereits. Bitte einen Moment warten.']);
}

// $post: null = GET, sonst Formulardaten. Liefert [http_code, header, body, effektive URL].
function request($url, $jar, $post = null, $follow = false)
{
    global $deadline;
    $remaining = (int)floor($deadline - microtime(true));
    if ($remaining < 2) {
        fail('Zeitueberschreitung bei der Anmeldung: Porsche antwortet zu langsam. Bitte spaeter erneut versuchen.');
    }
    $ch = curl_init($url);
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HEADER => true,
        CURLOPT_FOLLOWLOCATION => $follow,
        CURLOPT_COOKIEJAR => $jar,
        CURLOPT_COOKIEFILE => $jar,
        CURLOPT_TIMEOUT => min(30, $remaining),
        CURLOPT_SSL_VERIFYPEER => true,
        CURLOPT_SSL_VERIFYHOST => 2,
        CURLOPT_USERAGENT => 'Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36',
    ]);
    if ($post !== null) {
        curl_setopt($ch, CURLOPT_POST, true);
        curl_setopt($ch, CURLOPT_POSTFIELDS, http_build_query($post));
    }
    $resp = curl_exec($ch);
    if ($resp === false) {
        $err = curl_error($ch);
        curl_close($ch);
        fail('Verbindungsfehler zu Porsche: ' . $err);
    }
    $code = curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $hsize = curl_getinfo($ch, CURLINFO_HEADER_SIZE);
    $eff = curl_getinfo($ch, CURLINFO_EFFECTIVE_URL);
    curl_close($ch);
    // bei FOLLOWLOCATION stehen mehrere Header-Bloecke hintereinander - der letzte zaehlt
    $blocks = preg_split("#\r?\n\r?\n#", trim(substr($resp, 0, $hsize)));
    return [$code, (string)end($blocks), (string)substr($resp, $hsize), $eff];
}
function location_of($headers)
{
    return preg_match('#^location:\s*(.+)$#mi', $headers, $m) ? trim($m[1]) : '';
}
function captcha_response($sid, $statefile, $state, $verifier, $image, $wrong)
{
    file_put_contents($statefile, json_encode(['state' => $state, 'verifier' => $verifier]));
    @chmod($statefile, 0600);
    out([
        'status' => 'captcha', 'sid' => $sid, 'image' => $image,
        'message' => $wrong ? 'Das Captcha war nicht korrekt. Bitte das neue Captcha eingeben.' : '',
    ]);
}

// Wenn eine Captcha-Loesung mit bekannter sid kommt: laufenden Login fortsetzen.
$state = '';
$verifier = '';
if ($captcha !== '' && is_file($statefile)) {
    $saved = json_decode((string)file_get_contents($statefile), true);
    $state = (string)($saved['state'] ?? '');
    $verifier = (string)($saved['verifier'] ?? '');
}

// 1) /authorize -> Loginseite, state einsammeln (nur wenn kein Login laeuft)
if ($state === '') {
    $captcha = '';
    $verifier = b64url(random_bytes(64));
    $q = http_build_query([
        'response_type' => 'code', 'client_id' => CLIENT_ID, 'redirect_uri' => REDIRECT,
        'audience' => AUDIENCE, 'scope' => SCOPE, 'state' => 'openwb',
        'code_challenge' => b64url(hash('sha256', $verifier, true)),
        'code_challenge_method' => 'S256',
    ]);
    [$hc, , $page, $eff] = request('https://' . AUTH . '/authorize?' . $q, $jar, null, true);
    parse_str((string)parse_url($eff, PHP_URL_QUERY), $qp);
    $state = $qp['state'] ?? '';
    if ($hc >= 400 || $state === '' || strpos((string)parse_url($eff, PHP_URL_PATH), '/u/login') !== 0) {
        error_log('Porsche auth: /authorize fehlgeschlagen, HTTP ' . $hc . ' ' . strtok($eff, '?'));
        fail('Die Porsche-Anmeldung konnte nicht gestartet werden (HTTP ' . $hc . '). '
            . 'Moeglicherweise hat Porsche die Anmeldung geaendert - bitte openWB aktualisieren.');
    }
    // Zeigt schon die Loginseite ein Captcha, muss es mit der E-Mail zusammen gesendet werden.
    $img = captcha_image($page);
    if ($img !== null) {
        captcha_response($sid, $statefile, $state, $verifier, $img, false);
    }
}

// 2) Identifier (E-Mail) - ggf. mit Captcha-Loesung
$data = [
    'state' => $state, 'username' => $email, 'js-available' => 'true',
    'webauthn-available' => 'false', 'is-brave' => 'false',
    'webauthn-platform-available' => 'false', 'action' => 'default',
];
if ($captcha !== '') {
    $data['captcha'] = $captcha;
}
[$hc, $headers, $body] = request('https://' . AUTH . '/u/login/identifier?state=' . rawurlencode($state), $jar, $data);
if ($hc == 401) {
    fail('E-Mail wurde abgelehnt.');
}
if ($hc == 400) {
    // Captcha noetig (oder falsch geloest): das Bild steht in der Antwort selbst.
    $img = captcha_image($body);
    if ($img !== null) {
        captcha_response($sid, $statefile, $state, $verifier, $img, $captcha !== '');
    }
    error_log('Porsche auth: HTTP 400 im E-Mail-Schritt ohne erkennbares Captcha.');
    fail('Porsche hat die Anmeldung abgelehnt (E-Mail-Schritt). Bitte E-Mail-Adresse pruefen '
        . 'und erneut versuchen.');
}
@unlink($statefile);
if (strpos(location_of($headers), '/u/login/password') === false) {
    fail('Unerwartete Antwort im E-Mail-Schritt (HTTP ' . $hc . ').');
}

// 3) Passwort
[$hc, $headers] = request('https://' . AUTH . '/u/login/password?state=' . rawurlencode($state), $jar, [
    'state' => $state, 'username' => $email, 'password' => $password, 'action' => 'default',
]);
if ($hc == 400) {
    fail('Passwort wurde abgelehnt.');
}
$next = location_of($headers);
if ($next === '') {
    fail('Unerwartete Antwort im Passwort-Schritt (HTTP ' . $hc . ').');
}
sleep(2); // Auth0 braucht kurz, bis der Resume-Pfad gueltig ist

// 4) Weiterleitungskette bis zum Authorization-Code verfolgen
$url = absolute_url('https://' . AUTH . '/', $next);
$code = '';
for ($i = 0; $i < MAX_RESUME_REDIRECTS; $i++) {
    parse_str((string)parse_url($url, PHP_URL_QUERY), $cp);
    if (!empty($cp['code'])) {
        $code = $cp['code'];
        break;
    }
    if (parse_url($url, PHP_URL_SCHEME) !== 'https' || parse_url($url, PHP_URL_HOST) !== AUTH) {
        break; // nur per https und nur innerhalb von Auth0 weiterverfolgen
    }
    [$hc, $headers, $body] = request($url, $jar);
    $loc = location_of($headers);
    if (in_array($hc, [301, 302, 303, 307, 308], true) && $loc !== '') {
        $url = absolute_url($url, $loc);
        continue;
    }
    if ($hc == 200 && strpos((string)parse_url($url, PHP_URL_PATH), PASSKEY_ENROLLMENT_PATH) !== false) {
        // optionale Passkey-Einrichtung ablehnen
        $ctx = login_context($body);
        $tstate = $ctx['transaction']['state'] ?? '';
        if ($tstate === '') {
            fail('Porsche verlangt eine Passkey-Einrichtung, die nicht uebersprungen werden konnte.');
        }
        $form = $ctx['untrusted_data']['submitted_form_data'] ?? $ctx['untrustedData']['submittedFormData'] ?? [];
        $form = is_array($form) ? $form : [];
        $form['state'] = $tstate;
        $form['action'] = 'abort-passkey-enrollment';
        [$hc, $headers] = request($url, $jar, $form);
        $loc = location_of($headers);
        if (!in_array($hc, [302, 303], true) || $loc === '') {
            fail('Porsche verlangt eine Passkey-Einrichtung, die nicht uebersprungen werden konnte.');
        }
        $url = absolute_url($url, $loc);
        continue;
    }
    error_log('Porsche auth: unerwartete Antwort HTTP ' . $hc . ' bei ' . strtok($url, '?'));
    break;
}
if ($code === '') {
    // auch das Ziel der letzten Weiterleitung auswerten
    parse_str((string)parse_url($url, PHP_URL_QUERY), $cp);
    $code = $cp['code'] ?? '';
}
if ($code === '') {
    fail('Kein Authorization-Code erhalten. Bitte erneut versuchen.');
}

// 5) Token-Austausch
[$hc, , $body] = request('https://' . AUTH . '/oauth/token', $jar, [
    'client_id' => CLIENT_ID, 'grant_type' => 'authorization_code',
    'code' => $code, 'redirect_uri' => REDIRECT, 'code_verifier' => $verifier,
]);
@unlink($jar);

$tok = json_decode($body, true);
if ($hc != 200 || !is_array($tok) || empty($tok['refresh_token'])) {
    fail('Token-Austausch fehlgeschlagen (HTTP ' . $hc . ').');
}

out([
    'status' => 'ok',
    'access_token' => $tok['access_token'] ?? '',
    'refresh_token' => $tok['refresh_token'],
    'expires_at' => time() + (int)($tok['expires_in'] ?? 0),
    'message' => 'Porsche verbunden.',
]);
