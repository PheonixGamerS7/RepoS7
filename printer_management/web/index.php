<?php
require 'config.php';
if (empty($_SESSION['user'])) { header('Location: login.php'); exit; }

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    check_csrf();
    $action = (string)($_POST['action'] ?? '');
    $msg = 'Saved.';
    if ($action === 'printer') {
        $name = trim((string)($_POST['name'] ?? ''));
        if ($name === '') {
            $msg = 'Printer name is required.';
        } else {
            pm_insert('pm_printers', [
                'name' => $name,
                'location' => trim((string)($_POST['location'] ?? '')),
                'cost_per_page' => max(0, (float)($_POST['cost'] ?? 0)),
            ], ['on_conflict' => 'name'], 'resolution=merge-duplicates,return=minimal');
        }
    } elseif ($action === 'remove') {
        $id = filter_var($_POST['id'] ?? null, FILTER_VALIDATE_INT);
        if ($id !== false && $id !== null && $id > 0) {
            pm_delete('pm_printers', ['id' => 'eq.' . $id]);
            $msg = 'Printer removed. Its history is kept.';
        } else {
            $msg = 'Invalid printer.';
        }
    } elseif ($action === 'clear') {
        pm_delete('pm_print_logs', ['id' => 'not.is.null']);
        $msg = 'Print history cleared.';
    } elseif ($action === 'password') {
        $password = (string)($_POST['password'] ?? '');
        if (strlen($password) < 12) {
            $msg = 'Use at least 12 characters.';
        } else {
            pm_patch('pm_users', ['username' => 'eq.' . $_SESSION['user']], [
                'password_hash' => password_hash($password, PASSWORD_DEFAULT),
            ]);
        }
    }
    $_SESSION['msg'] = $msg;
    header('Location: index.php');
    exit;
}

$search = trim((string)($_GET['q'] ?? ''));
$search = mb_substr($search, 0, 100, 'UTF-8');
$from = (string)($_GET['from'] ?? '');
$to = (string)($_GET['to'] ?? '');
function valid_filter_date(string $value): string {
    if ($value === '') return '';
    $parsed = DateTimeImmutable::createFromFormat('!Y-m-d', $value);
    return $parsed && $parsed->format('Y-m-d') === $value ? $value : '';
}
$from = valid_filter_date($from);
$to = valid_filter_date($to);

if (isset($_GET['export'])) {
    header('Content-Type: text/csv; charset=utf-8');
    header('Content-Disposition: attachment; filename=print_history.csv');
    $out = fopen('php://output', 'w');
    fputcsv($out, ['Time','Printer','User','Computer','Document','Pages','Cost']);
    $offset = 0;
    do {
        $export = pm_rpc('pm_dashboard_data', [
            'p_search' => $search,
            'p_from' => $from !== '' ? $from : null,
            'p_to' => $to !== '' ? $to : null,
            'p_limit' => 500,
            'p_offset' => $offset,
        ]);
        $rows = $export['rows'] ?? [];
        foreach ($rows as $row) {
            $values = [
                $row['printed_at'], $row['printer'], $row['user_name'], $row['computer'],
                $row['document_name'], $row['pages'], $row['cost'],
            ];
            fputcsv($out, array_map(
                static fn($value) => preg_match('/^[=+\-@]/', (string)$value) ? "'" . $value : $value,
                $values
            ));
        }
        $offset += count($rows);
    } while (count($rows) === 500);
    fclose($out);
    exit;
}

function live(string $search, string $from, string $to): void {
    $data = pm_rpc('pm_dashboard_data', [
        'p_search' => $search,
        'p_from' => $from !== '' ? $from : null,
        'p_to' => $to !== '' ? $to : null,
        'p_limit' => 200,
        'p_offset' => 0,
    ]);
    $totals = $data['totals'] ?? ['jobs' => 0, 'pages' => 0, 'cost' => 0];
    echo '<div class="totals"><div><b>' . (int)$totals['pages'] . '</b>pages</div><div><b>'
        . (int)$totals['jobs'] . '</b>jobs</div><div><b>' . CURRENCY
        . number_format((float)$totals['cost'], 2) . '</b>cost</div></div>';
    echo '<div class="scroll"><table><tr><th>Document<th>User<th>Printer<th class="n">Pages<th class="n">Cost<th>Printed</tr>';
    foreach (($data['rows'] ?? []) as $row) {
        echo '<tr><td>' . h($row['document_name']) . '<td>' . h($row['user_name']) . '<small>'
            . h($row['computer']) . '</small><td>' . h($row['printer']) . '<td class="n">'
            . (int)$row['pages'] . '<td class="n">' . CURRENCY . number_format((float)$row['cost'], 2)
            . '<td>' . h(date('d M Y, h:i A', strtotime($row['printed_at']))) . '</tr>';
    }
    if (empty($data['rows'])) echo '<tr><td colspan="6">No print jobs to show. Start the monitor script, then print something.</tr>';
    echo '</table></div><h2>Top users</h2><div class="scroll"><table><tr><th>User<th class="n">Pages<th class="n">Cost</tr>';
    foreach (($data['top_users'] ?? []) as $user) {
        echo '<tr><td>' . h($user['user_name']) . '<td class="n">' . (int)$user['pages']
            . '<td class="n">' . CURRENCY . number_format((float)$user['cost'], 2) . '</tr>';
    }
    echo '</table></div>';
}

if (isset($_GET['partial'])) { live($search, $from, $to); exit; }

function printer_form(?array $printer = null): void {
    echo '<form method="post">' . csrf();
    if ($printer) {
        echo '<strong>' . h($printer['name']) . '<small>' . (int)$printer['pages'] . ' pages printed</small></strong>'
            . '<input type="hidden" name="name" value="' . h($printer['name']) . '"><input type="hidden" name="id" value="' . (int)$printer['id'] . '">';
    } else {
        echo '<input name="name" placeholder="Exact Windows printer name" aria-label="Printer name" required>';
    }
    echo '<input name="location" placeholder="Location" aria-label="Location" value="' . h($printer['location'] ?? '') . '">'
        . '<input name="cost" type="number" step="0.01" min="0" aria-label="Cost per page" title="Cost per page" value="'
        . h($printer['cost_per_page'] ?? '1.00') . '"><button name="action" value="printer">'
        . ($printer ? 'Save' : 'Add printer') . '</button>';
    if ($printer) echo '<button class="danger" name="action" value="remove">Remove</button>';
    echo '</form>';
}

page_head('Printer Management');
?>
<header><h1>Printer Management</h1><a href="logout.php">Sign out <?= h($_SESSION['user']) ?></a></header>
<main>
  <?php if (!empty($_SESSION['msg'])): ?><p class="msg"><?= h($_SESSION['msg']) ?></p><?php unset($_SESSION['msg']); endif ?>
  <form method="get">
    <input name="q" placeholder="Search document, user or printer" aria-label="Search" value="<?= h($search) ?>">
    <label>From <input type="date" name="from" value="<?= h($from) ?>"></label>
    <label>To <input type="date" name="to" value="<?= h($to) ?>"></label>
    <button>Filter</button><button name="export" value="1">Download CSV</button><a href="index.php">Clear filters</a>
  </form>
  <div id="live"><?php live($search, $from, $to) ?></div>

  <h2>Printers and cost per page</h2>
  <?php
  foreach (pm_select('pm_printer_summary', ['select' => '*', 'order' => 'name.asc']) as $printer) printer_form($printer);
  printer_form();
  ?>

  <h2>Settings</h2>
  <form method="post"><?= csrf() ?><input type="password" name="password" minlength="12" placeholder="New password (12+ characters)" aria-label="New password" required><button name="action" value="password">Change password</button></form>
  <form method="post" onsubmit="return confirm('Delete all print history? This cannot be undone.')"><?= csrf() ?><button class="danger" name="action" value="clear">Clear print history</button></form>
</main>
<script>
setInterval(async () => {
  const url = new URL(location.href);
  url.searchParams.delete('export');
  url.searchParams.set('partial', 1);
  try {
    const res = await fetch(url);
    if (res.redirected) return location.reload();
    if (res.ok) document.getElementById('live').innerHTML = await res.text();
  } catch (e) {
    console.error('Could not refresh print history:', e);
  }
}, 5000);
</script>
