# Printer Management System

Windows print jobs are collected by a PowerShell monitor and displayed on a PHP dashboard. Source code is stored in GitHub; printer records are stored in Supabase.

## Features

- Live print-job history, printer list, locations, and cost per page
- Search, date filters, totals, top users, and CSV export
- First-run administrator setup, sign-in, password change, and history reset
- Windows PrintService event monitor with retry-safe event IDs

## Supabase setup

1. Open the Supabase project `https://ulrfqdlphimzhresfndp.supabase.co`.
2. In **SQL Editor**, run [`database.sql`](./database.sql). It creates the `pm_*` tables, enables row-level security, and grants database access only to the server-side `service_role`.
3. Copy `.env.example` to `.env`. Keep `.env` private and never commit or send its contents.
4. Set:
   - `SUPABASE_URL` to the project URL above.
   - `SUPABASE_SECRET_KEY` to a server-side secret key from Supabase **Project Settings → API Keys**. It bypasses row-level security: use it only in this PHP server's private `.env`; send it in the `apikey` header only, never as a Bearer token, in browser JavaScript, or to the PowerShell monitor.
   - `PRINTER_API_KEY` and `PRINTER_SETUP_KEY` to two different random secrets, each at least 32 characters.

For example, generate two random values in PowerShell:

```powershell
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 32
$rng.GetBytes($bytes)
[BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
$rng.Dispose()
```

Run it twice and use a different value for each secret.

## Windows / XAMPP setup

1. Install XAMPP with PHP 8.0+ and enable PHP's `curl` and `mbstring` extensions.
2. Copy the contents of `web` to `C:\xampp\htdocs\printer_management`.
3. Copy `.env.example` to `C:\xampp\htdocs\printer_management\.env` and set the values above. The included `.htaccess` denies direct web access to `.env` and `config.php`; keep Apache `.htaccess` support enabled.
4. Start Apache. If IIS already owns port 80, configure Apache for another port (such as 8080) or stop IIS only if you intend to do so.
5. Open `http://localhost/printer_management/setup.php` (or your configured Apache port). Create the first admin using `PRINTER_SETUP_KEY` and a unique password of at least 12 characters. Setup is disabled after the first admin exists.
6. Sign in at `http://localhost/printer_management/login.php`.

The database is not initialized with a default admin password. If this PHP app is exposed beyond localhost, use HTTPS and protect the private `.env` file and server.

## Start the Windows monitor

Set `PRINTER_API_KEY` in the same Administrator PowerShell session to exactly match the value in `.env`, then run:

```powershell
$env:PRINTER_API_KEY = 'the-same-private-value-from-.env'
powershell -ExecutionPolicy Bypass -File .\printer_monitor.ps1
```

The monitor requires Administrator privileges and enables the Windows PrintService Operational log. Run it only on a PC whose print jobs you want to collect. It sends events to `http://localhost/printer_management/api.php` by default; set `PRINTER_API_URL` before starting it if the dashboard uses another host or port.

## Security and operations

- The Supabase service-role key and setup/API secrets belong only in the untracked `.env`.
- Supabase RLS is enabled; anonymous and authenticated clients receive no table access. The PHP backend uses the service key server-side.
- Passwords are stored as PHP password hashes. The setup page can create only the first admin.
- Event uploads require the separate `X-Api-Key`; repeated Windows print events are de-duplicated.
- GitHub contains application source, not print history or credentials.

## Troubleshooting

- **Missing configuration:** ensure `.env` is beside `config.php` in the deployed web directory, or in this project folder while developing.
- **Supabase HTTP errors:** verify the project URL, service-role key, and that the SQL migration completed successfully.
- **cURL missing:** enable `extension=curl` in the active PHP `php.ini`, then restart Apache.
- **No print jobs:** confirm the monitor is running as Administrator, the Operational log is enabled, and the API URL/key match the web app.
