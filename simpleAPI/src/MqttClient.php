<?php

namespace SimpleAPI;

/**
 * MQTT Client mit mosquitto_sub/mosquitto_pub
 * Einfach, robust und funktioniert sofort
 */
class MqttClient
{
    private const LOCAL_BROKER_CERT = '/etc/mosquitto/certs/openwb.pem';

    private $server;
    private $port;
    private $validate_cert;
    private $username;
    private $password;
    private $clientid;

    // Cache für bekannte IDs
    private static $knownIds = [];

    public function __construct($config)
    {
        $this->server = $config['mqtt']['server'] ?? 'localhost';
        $this->port = $config['mqtt']['port'] ?? 1884;
        $this->validate_cert = $config['mqtt']['validate_cert'] ?? false;
        $this->username = $config['mqtt']['username'] ?? '';
        $this->password = $config['mqtt']['password'] ?? '';
        $this->clientid = $config['mqtt']['clientid'] ?? 'SimpleAPI_' . uniqid();
    }

    /**
     * MQTT-Anmeldedaten aktualisieren
     */
    public function setCredentials($username, $password)
    {
        $this->username = $username;
        $this->password = $password;
    }

    /**
     * Verbindung testen
     */
    public function connect()
    {
        // Test-Verbindung mit mosquitto_sub
        $cmd = $this->buildMosquittoCommand('sub', 'test/connection', '', 1);
        $result = shell_exec($cmd . ' 2>&1');

        // Wenn kein Fehler zurückkommt, ist die Verbindung OK
        return !preg_match('/error|failed|unable/i', $result ?? '');
    }

    /**
     * Anmeldedaten am MQTT Broker testen
     */
    public function testCredentials($username, $password)
    {
        // Test-Verbindung mit mosquitto_sub (sehr kurzes Timeout)
        $cmd = $this->buildMosquittoCommandWithCredentials('sub', '$SYS/broker/uptime', '', 1, 2, $username, $password);
        $result = shell_exec($cmd . ' 2>&1');
        
        // Prüfen auf Authentifizierungsfehler
        if (preg_match('/not authorised|connection refused|authentication failed|username or password invalid/i', $result ?? '')) {
            return false;
        }
        
        // Prüfen auf andere schwerwiegende Fehler
        if (preg_match('/connection error|network unreachable|no such host/i', $result ?? '')) {
            return false;
        }
        
        return true;
    }

    /**
     * Wert aus MQTT Topic lesen
     */
    public function getValue($topic)
    {
        $cmd = $this->buildMosquittoCommand('sub', $topic, '', 1);
        $output = shell_exec($cmd . ' 2>/dev/null');
        $value = trim($output ?? '');

        if ($value === '') {
            throw new \Exception("No data received for topic: $topic");
        }

        // Bei mosquitto_sub mit -v wird das Format "topic value" ausgegeben
        // Wir müssen das Topic-Präfix entfernen
        if (strpos($value, $topic . ' ') === 0) {
            $value = substr($value, strlen($topic . ' '));
        }

        return $value;
    }

    /**
     * Mehrere Topics gleichzeitig abfragen (Performance-Optimierung)
     */
    public function getMultipleValues($topics)
    {
        $results = [];

        $cmd = $this->buildMosquittoCommand('sub', $topics, '', count($topics));
        $cmd .= ' 2>/dev/null';

        $output = shell_exec($cmd);
        $lines = explode("\n", trim($output ?? ''));

        foreach ($lines as $line) {
            if (strpos($line, ' ') !== false) {
                list($topic, $value) = explode(' ', $line, 2);
                $results[$topic] = $value;
            }
        }

        // Nur Topics zurückgeben, die erfolgreich abgerufen wurden
        return $results;
    }

    /**
     * Alle Werte für ein MQTT-Wildcard-Topic lesen.
     */
    public function getValuesByWildcard($topicPattern)
    {
        $results = [];

        $cmd = $this->buildMosquittoCommand('sub', $topicPattern, '');
        $cmd .= ' 2>/dev/null';

        $output = shell_exec($cmd);
        $lines = explode("\n", trim($output ?? ''));

        foreach ($lines as $line) {
            if (strpos($line, ' ') !== false) {
                list($topic, $value) = explode(' ', $line, 2);
                $results[$topic] = $value;
            }
        }

        return $results;
    }

    /**
     * Wert in MQTT Topic schreiben
     */
    public function setValue($topic, $value)
    {
        $cmd = $this->buildMosquittoCommand('pub', $topic, $value);
        $result = shell_exec($cmd . ' 2>&1');

        // Prüfen ob Fehler aufgetreten sind
        if (preg_match('/error|failed|unable/i', $result ?? '')) {
            throw new \Exception("Failed to publish to topic: $topic - $result");
        }

        return true;
    }

    /**
     * Mosquitto-Kommando erstellen
     */
    private function buildMosquittoCommand($type, $topics, $message = '', $count = null, $timeout = 1, $extraArgs = [])
    {
        return $this->buildMosquittoCommandWithCredentials($type, $topics, $message, $count, $timeout, $this->username, $this->password, $extraArgs);
    }

    /**
     * Mosquitto-Kommando mit spezifischen Anmeldedaten erstellen
     */
    private function buildMosquittoCommandWithCredentials($type, $topics, $message = '', $count = null, $timeout = 1, $username = null, $password = null, $extraArgs = [])
    {
        $binary = $type === 'sub' ? 'mosquitto_sub' : 'mosquitto_pub';

        $cmd = sprintf(
            "%s -h %s -p %d",
            $binary,
            escapeshellarg($this->server),
            $this->port
        );

        // Den lokalen Broker auch dann prüfen, wenn sein Zertifikat im
        // System-Truststore nicht indiziert ist. Andere Broker unverändert lassen.
        if ((int) $this->port === 8883 &&
            in_array(strtolower($this->server), ['localhost', '127.0.0.1', '::1'], true) &&
            is_readable(self::LOCAL_BROKER_CERT)) {
            $cmd .= ' --tls-use-os-certs --cafile ' . escapeshellarg(self::LOCAL_BROKER_CERT);
        }

        // Nur den Hostnamen nicht prüfen, falls so konfiguriert.
        if (!$this->validate_cert) {
            $cmd .= " --insecure";
        }

        // Username/Passwort hinzufügen falls konfiguriert
        $useUsername = $username !== null ? $username : $this->username;
        $usePassword = $password !== null ? $password : $this->password;
        
        if (!empty($useUsername)) {
            $cmd .= sprintf(" -u %s", escapeshellarg($useUsername));
        }
        if (!empty($usePassword)) {
            $cmd .= sprintf(" -P %s", escapeshellarg($usePassword));
        }

        // Topic(s) hinzufügen
        if (is_array($topics)) {
            foreach ($topics as $topic) {
                $cmd .= sprintf(" -t %s", escapeshellarg($topic));
            }
        } else {
            $cmd .= sprintf(" -t %s", escapeshellarg($topics));
        }

        // Count und Timeout für subscribe
        if ($type === 'sub') {
            // Ausgabe des Topics erzwingen
            $cmd .= " -v";
            if ($count !== null) {
                $cmd .= sprintf(" -C %d", intval($count));
            }
            if ($timeout !== null) {
                $cmd .= sprintf(" -W %d", intval($timeout));
            }
        }

        // Message für publish
        if ($type === 'pub' && $message !== '') {
            $cmd .= sprintf(" -m %s", escapeshellarg($message));
        }

        // Extra-Argumente hinzufügen
        foreach ($extraArgs as $arg) {
            $cmd .= " " . $arg;
        }

        return $cmd;
    }

    /**
     * Scan-Konfiguration je Typ: welches Wildcard-Topic zuverlässig für jedes konfigurierte
     * Gerät dieses Typs publiziert wird, und wie die ID daraus extrahiert wird.
     */
    private function getScanConfig()
    {
        return [
            'chargepoint' => ['pattern' => 'openWB/chargepoint/+/get/imported', 'regex' => '/openWB\/chargepoint\/(\d+)\/get\/imported\s+(.+)/'],
            'bat' => ['pattern' => 'openWB/bat/+/get/imported', 'regex' => '/openWB\/bat\/(\d+)\/get\/imported\s+(.+)/'],
            'pv' => ['pattern' => 'openWB/pv/+/get/exported', 'regex' => '/openWB\/pv\/(\d+)\/get\/exported\s+(.+)/'],
            'counter' => ['pattern' => 'openWB/counter/+/get/imported', 'regex' => '/openWB\/counter\/(\d+)\/get\/imported\s+(.+)/'],
            'consumer' => ['pattern' => 'openWB/consumer/+/module', 'regex' => '/openWB\/consumer\/(\d+)\/module\s+(.+)/'],
            'io' => ['pattern' => 'openWB/io/states/+/get/digital_output', 'regex' => '/openWB\/io\/states\/(\d+)\/get\/digital_output\s+(.+)/']
        ];
    }

    /**
     * Zusaetzliche Scan-Konfigurationen, die nur fuer die Auto-ID genutzt werden
     * und nicht in list_components erscheinen.
     *
     * io_input: IO-Geraete mit Eingaengen. openWB publiziert get/digital_output nur
     * fuer Geraete mit Ausgaengen; reine Eingabe-Geraete werden ueber 'io' daher
     * nicht gefunden. Die *_prev-Topics werden durch den Regex ausgeschlossen.
     */
    private function getAuxiliaryScanConfig()
    {
        return [
            'io_input' => ['pattern' => 'openWB/io/states/+/get/+', 'regex' => '/openWB\/io\/states\/(\d+)\/get\/(?:digital|analog)_input\s+(.+)/']
        ];
    }

    /**
     * Alle verfügbaren IDs für einen bestimmten Typ finden (MQTT Wildcard Scan).
     * Wirft eine Exception, wenn keine Geräte gefunden wurden (genutzt von getLowestId, wo ein
     * leeres Ergebnis ein echter Fehlerfall ist).
     */
    public function findAvailableIds($type)
    {
        $ids = $this->scanAvailableIds($type);

        if (empty($ids)) {
            throw new \Exception("No {$type} devices found via MQTT wildcard scan");
        }

        return $ids;
    }

    /**
     * Wie findAvailableIds(), aber ohne Exception bei leerem Ergebnis - für list_components, wo
     * ein Typ ohne konfigurierte Geräte kein Fehler, sondern schlicht eine leere Liste ist.
     */
    private function scanAvailableIds($type)
    {
        $config = $this->getScanConfig()[$type] ?? $this->getAuxiliaryScanConfig()[$type] ?? null;
        if ($config === null) {
            throw new \Exception("Unsupported type for ID scan: {$type}");
        }

        $pattern = $config['pattern'];
        $matchRegex = $config['regex'];

        $cmd = $this->buildMosquittoCommand('sub', $pattern, '');
        $cmd .= ' 2>/dev/null';

        $output = shell_exec($cmd);
        $ids = [];

        if ($output) {
            $lines = explode("\n", trim($output));
            foreach ($lines as $line) {
                if (preg_match($matchRegex, $line, $matches)) {
                    $id = intval($matches[1]);
                    $value = trim($matches[2]);

                    // Nur IDs mit gültigen Werten (bei IO/Consumer auch JSON erlaubt)
                    if ($value !== '' && $value !== 'null' &&
                        ($type === 'io' || $type === 'io_input' || $type === 'consumer' || is_numeric($value))) {
                        $ids[] = $id;
                    }
                }
            }
        }

        // array_unique() zuerst (behält Original-Keys, ggf. lückenhaft), dann sort() zum
        // Schluss, da sort() die Keys wieder lückenlos ab 0 durchnummeriert - sonst würde
        // json_encode() bei entfernten Duplikaten ein Objekt statt ein Array ausgeben.
        $ids = array_unique($ids);
        sort($ids, SORT_NUMERIC);
        return $ids;
    }

    /**
     * Alle verfügbaren IDs für alle bekannten Typen auf einmal finden (für list_components).
     * Typen ohne konfigurierte Geräte liefern eine leere Liste statt einer Exception.
     */
    public function findAllAvailableIds()
    {
        $result = [];
        foreach (array_keys($this->getScanConfig()) as $type) {
            // Öffentlicher Name: 'bat' intern, aber 'battery' in Parametern/Antworten üblich.
            $publicName = $type === 'bat' ? 'battery' : $type;
            $result[$publicName] = $this->scanAvailableIds($type);
        }
        return $result;
    }

    /**
     * Niedrigste verfügbare ID für einen Typ finden (Dynamische Erkennung)
     */
    public function getLowestId($type)
    {
        // Cache prüfen
        if (isset(self::$knownIds[$type])) {
            return self::$knownIds[$type];
        }

        // Alle verfügbaren IDs für diesen Typ finden
        $availableIds = $this->findAvailableIds($type);

        if (!empty($availableIds)) {
            // Niedrigste ID zurückgeben
            sort($availableIds, SORT_NUMERIC);
            $lowestId = $availableIds[0];
            self::$knownIds[$type] = $lowestId;
            return $lowestId;
        }

        return null;
    }

    /**
     * Verbindung schließen (dummy für Kompatibilität)
     */
    public function disconnect()
    {
        // Nicht nötig bei mosquitto_sub/pub
    }

    public function __destruct()
    {
        $this->disconnect();
    }
}
