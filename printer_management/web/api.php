<?php
require 'config.php';
header('Content-Type: text/plain; charset=utf-8');

if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !hash_equals(PRINTER_API_KEY, $_SERVER['HTTP_X_API_KEY'] ?? '')) {
    http_response_code(403);
    exit('Forbidden');
}

$data = json_decode(file_get_contents('php://input'), true);
if (!is_array($data)
        || !isset($data['printer'], $data['record_id'], $data['pages'], $data['time'])
        || !is_string($data['printer']) || trim($data['printer']) === ''
        || !filter_var($data['record_id'], FILTER_VALIDATE_INT)
        || !is_numeric($data['pages']) || (int)$data['pages'] < 0
        || !is_string($data['time'])) {
    http_response_code(400);
    exit('Bad request');
}

$eventTime = DateTimeImmutable::createFromFormat('!Y-m-d\TH:i:s', $data['time']);
$timeErrors = DateTimeImmutable::getLastErrors();
if (!$eventTime || ($timeErrors !== false && ($timeErrors['warning_count'] || $timeErrors['error_count']))) {
    http_response_code(400);
    exit('Invalid event time');
}

try {
    $printer = trim($data['printer']);
    pm_insert('pm_printers', ['name' => $printer], ['on_conflict' => 'name'], 'resolution=ignore-duplicates,return=minimal');
    $printers = pm_select('pm_printers', [
        'select' => 'cost_per_page',
        'name' => 'eq.' . $printer,
        'limit' => '1',
    ]);
    if (!$printers) {
        throw new RuntimeException('Printer registration did not return a row.');
    }

    pm_insert('pm_print_logs', [
        'record_id' => (int)$data['record_id'],
        'printer' => $printer,
        'document_name' => substr((string)($data['document'] ?? ''), 0, 255),
        'user_name' => substr((string)($data['user'] ?? ''), 0, 100),
        'computer' => substr((string)($data['computer'] ?? ''), 0, 100),
        'pages' => (int)$data['pages'],
        'cost' => (int)$data['pages'] * (float)$printers[0]['cost_per_page'],
        'printed_at' => $eventTime->format('Y-m-d H:i:s'),
    ], ['on_conflict' => 'computer,record_id,printed_at'], 'resolution=ignore-duplicates,return=minimal');
    echo 'OK';
} catch (RuntimeException $error) {
    error_log('Printer event storage failed: ' . $error->getMessage());
    http_response_code(502);
    echo 'Storage service unavailable';
}
