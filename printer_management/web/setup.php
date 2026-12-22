<?php
require 'config.php';
$users = pm_select('pm_users', ['select' => 'username', 'limit' => '1']);
$error = '';
$complete = false;

if (!$users && $_SERVER['REQUEST_METHOD'] === 'POST') {
    check_csrf();
    $setupKey = (string)($_POST['setup_key'] ?? '');
    $username = trim((string)($_POST['username'] ?? ''));
    $password = (string)($_POST['password'] ?? '');
    if (!hash_equals(PRINTER_SETUP_KEY, $setupKey)) {
        $error = 'Invalid setup key.';
    } elseif (!preg_match('/^[A-Za-z0-9_.-]{3,50}$/', $username)) {
        $error = 'Username must be 3–50 characters using letters, numbers, dot, underscore or hyphen.';
    } elseif (strlen($password) < 12) {
        $error = 'Choose a password with at least 12 characters.';
    } else {
        $users = pm_select('pm_users', ['select' => 'username', 'limit' => '1']);
        if ($users) {
            $complete = true;
        } else {
            pm_insert('pm_users', [
                'username' => $username,
                'password_hash' => password_hash($password, PASSWORD_DEFAULT),
            ], [], 'return=minimal');
            $complete = true;
        }
    }
}

page_head('Administrator setup');
?>
<main class="login">
  <h1>Administrator setup</h1>
  <?php if ($complete || $users): ?>
    <p class="msg">Administrator setup is complete. <a href="login.php">Sign in</a>.</p>
  <?php else: ?>
    <?php if ($error): ?><p class="msg"><?= h($error) ?></p><?php endif ?>
    <p>Use the setup key from your private <code>.env</code> file. This page is disabled after the first administrator is created.</p>
    <form method="post">
      <?= csrf() ?>
      <label for="k">Setup key</label><input id="k" name="setup_key" type="password" required autocomplete="off">
      <label for="u">Admin username</label><input id="u" name="username" required minlength="3" maxlength="50" autocomplete="username">
      <label for="p">Password (at least 12 characters)</label><input id="p" name="password" type="password" required minlength="12" autocomplete="new-password">
      <button>Create administrator</button>
    </form>
  <?php endif ?>
</main>
