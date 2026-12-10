<?php
// Temporary capability check: upload separately, inspect once, then DELETE publicly.
declare(strict_types=1);
ini_set('display_errors', '0');
umask(0077);
header('Content-Type: application/json');
header('Cache-Control: no-store');
$config = '/home/daftard1/.config/dana-shop/config.json';
$queue = '/home/daftard1/.local/share/dana-shop/queue';
$temporary = is_dir($queue) ? tempnam($queue, '.probe-') : false;
$write = $temporary !== false;
if ($write) unlink($temporary);
echo json_encode([
    'php_executed' => true,
    'php_supported' => PHP_VERSION_ID >= 70400,
    'hmac' => function_exists('hash_hmac') && function_exists('hash_equals'),
    'flock' => function_exists('flock'),
    'config_readable' => is_readable($config),
    'private_queue_writable' => $write,
    'exec_available_optional' => function_exists('exec'),
    'proc_open_available_optional' => function_exists('proc_open'),
]);
