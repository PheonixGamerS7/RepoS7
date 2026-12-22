<?php
declare(strict_types=1);

function load_local_env(): void {
    $paths = [dirname(__DIR__) . DIRECTORY_SEPARATOR . '.env', __DIR__ . DIRECTORY_SEPARATOR . '.env'];
    foreach ($paths as $path) {
        if (!is_file($path) || !is_readable($path)) continue;
        foreach (file($path, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
            $line = trim($line);
            if ($line === '' || str_starts_with($line, '#') || !str_contains($line, '=')) continue;
            [$name, $value] = explode('=', $line, 2);
            $name = trim($name);
            $value = trim($value);
            if ($name === '' || getenv($name) !== false) continue;
            if (strlen($value) >= 2 && (($value[0] === '"' && substr($value, -1) === '"')
                    || ($value[0] === "'" && substr($value, -1) === "'"))) {
                $value = substr($value, 1, -1);
            }
            putenv($name . '=' . $value);
            $_ENV[$name] = $value;
        }
    }
}

load_local_env();

function required_env(string $name): string {
    $value = getenv($name);
    if ($value === false || trim($value) === '') {
        throw new RuntimeException("Missing {$name}. Copy .env.example to .env and configure it.");
    }
    return trim($value);
}

define('SUPABASE_URL', rtrim(required_env('SUPABASE_URL'), '/'));
define('SUPABASE_SECRET_KEY', required_env('SUPABASE_SECRET_KEY'));
define('PRINTER_API_KEY', required_env('PRINTER_API_KEY'));
define('PRINTER_SETUP_KEY', required_env('PRINTER_SETUP_KEY'));
define('CURRENCY', '₹');

if (filter_var(SUPABASE_URL, FILTER_VALIDATE_URL) === false
        || parse_url(SUPABASE_URL, PHP_URL_SCHEME) !== 'https') {
    throw new RuntimeException('SUPABASE_URL must be a valid HTTPS URL.');
}
foreach ([
    'SUPABASE_SECRET_KEY' => SUPABASE_SECRET_KEY,
    'PRINTER_API_KEY' => PRINTER_API_KEY,
    'PRINTER_SETUP_KEY' => PRINTER_SETUP_KEY,
] as $name => $secret) {
    if (strlen($secret) < 32 || str_contains($secret, 'replace-with-')) {
        throw new RuntimeException("{$name} must be a unique secret of at least 32 characters.");
    }
}

if (PHP_SAPI !== 'cli' && session_status() !== PHP_SESSION_ACTIVE) {
    session_start([
        'cookie_httponly' => true,
        'cookie_samesite' => 'Lax',
        'cookie_secure' => !empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off',
        'use_strict_mode' => true,
    ]);
    $_SESSION['csrf'] ??= bin2hex(random_bytes(32));
}

function supabase_request(string $method, string $resource, array $query = [], ?array $body = null, string $prefer = ''): array {
    if (!function_exists('curl_init')) {
        throw new RuntimeException('PHP cURL is required. Enable the cURL extension in php.ini.');
    }

    $url = SUPABASE_URL . '/rest/v1/' . ltrim($resource, '/');
    if ($query) $url .= '?' . http_build_query($query, '', '&', PHP_QUERY_RFC3986);

    $headers = [
        'apikey: ' . SUPABASE_SECRET_KEY,
        'Accept: application/json',
    ];
    if ($body !== null) $headers[] = 'Content-Type: application/json';
    if ($prefer !== '') $headers[] = 'Prefer: ' . $prefer;

    $handle = curl_init($url);
    curl_setopt_array($handle, [
        CURLOPT_CUSTOMREQUEST => strtoupper($method),
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER => $headers,
        CURLOPT_CONNECTTIMEOUT => 10,
        CURLOPT_TIMEOUT => 30,
    ]);
    if ($body !== null) {
        $json = json_encode($body, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR);
        curl_setopt($handle, CURLOPT_POSTFIELDS, $json);
    }

    $response = curl_exec($handle);
    $status = (int)curl_getinfo($handle, CURLINFO_RESPONSE_CODE);
    $curlError = curl_error($handle);
    curl_close($handle);
    if ($response === false) {
        error_log('Supabase request failed: ' . $curlError);
        throw new RuntimeException('Could not connect to Supabase. Check the URL and network connection.');
    }

    $decoded = $response === '' ? [] : json_decode($response, true);
    if ($status < 200 || $status >= 300) {
        $message = is_array($decoded) ? ($decoded['message'] ?? $decoded['error'] ?? 'Unknown Supabase error') : 'Invalid Supabase response';
        error_log("Supabase returned HTTP {$status}: {$message}");
        throw new RuntimeException("Supabase request failed (HTTP {$status}). Check the server configuration and database schema.");
    }
    if (!is_array($decoded)) {
        throw new RuntimeException('Supabase returned an invalid response.');
    }
    return $decoded;
}

function pm_select(string $table, array $query = []): array {
    return supabase_request('GET', $table, $query);
}

function pm_insert(string $table, array $rows, array $query = [], string $prefer = 'return=representation'): array {
    return supabase_request('POST', $table, $query, $rows, $prefer);
}

function pm_patch(string $table, array $query, array $values, string $prefer = 'return=minimal'): array {
    return supabase_request('PATCH', $table, $query, $values, $prefer);
}

function pm_delete(string $table, array $query, string $prefer = 'return=minimal'): array {
    return supabase_request('DELETE', $table, $query, null, $prefer);
}

function pm_rpc(string $function, array $arguments): array {
    return supabase_request('POST', 'rpc/' . $function, [], $arguments);
}

function h(mixed $value): string {
    return htmlspecialchars((string)$value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function csrf(): string {
    return '<input type="hidden" name="csrf" value="' . h($_SESSION['csrf'] ?? '') . '">';
}

function check_csrf(): void {
    if (!hash_equals($_SESSION['csrf'] ?? '', (string)($_POST['csrf'] ?? ''))) {
        http_response_code(400);
        exit('Session expired. Reload the page and try again.');
    }
}

function page_head(string $title): void {
    echo '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'
        . h($title) . '</title><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600&display=swap"><link rel="stylesheet" href="style.css">';
}
