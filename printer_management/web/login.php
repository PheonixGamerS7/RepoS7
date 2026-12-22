<?php
require 'config.php';
$error = '';
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    check_csrf();
    $username = trim((string)($_POST['username'] ?? ''));
    $users = pm_select('pm_users', [
        'select' => 'username,password_hash',
        'username' => 'eq.' . $username,
        'limit' => '1',
    ]);
    $user = $users[0] ?? null;
    if ($user && password_verify((string)($_POST['password'] ?? ''), $user['password_hash'])) {
        session_regenerate_id(true);
        $_SESSION['user'] = $user['username'];
        header('Location: index.php');
        exit;
    }
    $error = 'Wrong username or password.';
}
page_head('Sign in');
?>
<main class="login">
  <h1>Printer Management</h1>
  <?php if ($error): ?><p class="msg"><?= h($error) ?></p><?php endif ?>
  <form method="post">
    <?= csrf() ?>
    <label for="u">Username</label><input id="u" name="username" required autofocus autocomplete="username">
    <label for="p">Password</label><input id="p" name="password" type="password" required autocomplete="current-password">
    <button>Sign in</button>
  </form>
  <p><a href="setup.php">First-time administrator setup</a></p>
</main>
