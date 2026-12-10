<?php
// Public receiver: queues only. No shell, credentials, command output or Git in HTTP.
declare(strict_types=1);
ini_set('display_errors', '0');
umask(0077);
header('Content-Type: application/json');
header('Cache-Control: no-store');
function respond(int $code, string $status): void {
    http_response_code($code);
    echo json_encode(['status' => $status]);
    exit;
}
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    respond(405, 'method_not_allowed');
}
try {
    // Override is for isolated CLI tests; do not set it in Apache configuration.
    $configPath = getenv('DANA_DEPLOY_CONFIG') ?: '/home/daftard1/.config/dana-shop/config.json';
    $cfg = json_decode(file_get_contents($configPath), true, 512, JSON_THROW_ON_ERROR);
    if (($cfg['DEPLOY_ENABLED'] ?? false) !== true) respond(503, 'disabled');
    $body = file_get_contents('php://input', false, null, 0, 4097);
    if ($body === false || strlen($body) > 4096) respond(413, 'too_large');
    $secret = trim(file_get_contents($cfg['secret_file']));
    if (strlen($secret) < 64) respond(503, 'configuration_error');
    $signature = $_SERVER['HTTP_X_HUB_SIGNATURE_256'] ?? '';
    $expected = 'sha256=' . hash_hmac('sha256', $body, $secret);
    if (!hash_equals($expected, $signature)) respond(403, 'invalid_signature');
    $data = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
    if (!is_array($data) || ($data['repository'] ?? '') !== $cfg['repository'] ||
        ($data['ref'] ?? '') !== 'refs/heads/main' ||
        !is_string($data['sha'] ?? null) || !preg_match('/\A[0-9a-f]{40}\z/', $data['sha']) ||
        !is_string($data['run_id'] ?? null) || !preg_match('/\A[1-9][0-9]{0,19}\z/', $data['run_id']) ||
        !is_string($data['run_attempt'] ?? null) || !preg_match('/\A[1-9][0-9]{0,9}\z/', $data['run_attempt']) ||
        !is_int($data['timestamp'] ?? null) || abs(time() - $data['timestamp']) > 300) {
        respond(422, 'invalid_payload');
    }
    $queue = $cfg['state_dir'] . '/queue';
    if (!is_dir($queue) || !is_writable($queue)) respond(503, 'queue_unavailable');
    $lock = fopen($queue . '/receiver.lock', 'c');
    if (!$lock || !flock($lock, LOCK_EX)) respond(503, 'lock_unavailable');
    $path = $queue . '/' . $data['sha'] . '.json';
    if (is_file($path)) {
        $existing = json_decode(file_get_contents($path), true, 512, JSON_THROW_ON_ERROR);
        respond(200, $existing['status']);
    }
    $data['status'] = 'queued';
    $temporary = tempnam($queue, '.queue-');
    if ($temporary === false || file_put_contents($temporary, json_encode($data, JSON_THROW_ON_ERROR)) === false ||
        !rename($temporary, $path)) {
        respond(503, 'queue_write_failed');
    }
    respond(202, 'queued');
} catch (Throwable $error) {
    error_log('dana-shop webhook: request/configuration error');
    respond(503, 'receiver_error');
}
