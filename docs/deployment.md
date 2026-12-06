# Deploying on a DigitalOcean droplet (Docker + nginx)

```
Internet ──► nginx on the droplet (80/443, Let's Encrypt, rate limits)
               │  proxy_pass 127.0.0.1:8000
               ▼
            [web]        gunicorn + Flask           ┐  same image,
            [scheduler]  flask run-scheduler         ┘  docker compose
               └──── shared volume "data": /data/sydsocial.sqlite3
```

- **web** serves pages and calendar feeds. Its port is published on `127.0.0.1` only, so the
  only way in is through nginx.
- **scheduler** runs the fixture check every `FLASK_CHECK_INTERVAL_MINUTES` (default 30):
  it emails subscribers about changes and deletes expired data.
- Both containers run as an unprivileged user and share one SQLite file on a Docker volume.

The files involved: [Dockerfile](../Dockerfile), [compose.yaml](../compose.yaml),
[.env.example](../.env.example) and [deploy/nginx/sydsocial-ics.conf](../deploy/nginx/sydsocial-ics.conf).

## 1. Before you start

- A droplet running Ubuntu (22.04 or 24.04). The smallest size is plenty.
- A domain or subdomain (e.g. `fixtures.example.com`) with an **A record** pointing at the
  droplet's IP address.
- An SMTP account to send email from (see [Email](#email) below). You can deploy without one
  first: emails are then only written to the logs.

## 2. Install Docker, nginx and certbot

Install Docker Engine and the Compose plugin following Docker's guide for Ubuntu:
<https://docs.docker.com/engine/install/ubuntu/>. Then:

```sh
sudo apt update
sudo apt install -y nginx certbot python3-certbot-nginx
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

Don't open port 8000. The app is published on `127.0.0.1:8000` only, which matters because
Docker's own firewall rules bypass ufw for ports published on all interfaces.

## 3. Get the code and configure it

```sh
sudo git clone https://github.com/KristianMansfield/SydSocialBasketball-ICS-Generator.git /opt/sydsocial-ics
cd /opt/sydsocial-ics
sudo cp .env.example .env
sudo chmod 600 .env
sudo nano .env
```

Fill in at least:

| Setting | Value |
| --- | --- |
| `FLASK_SECRET_KEY` | Output of `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Never change it afterwards: that breaks the links in emails already sent. |
| `FLASK_PUBLIC_URL` | `https://fixtures.example.com` (your domain) |
| `FLASK_OPERATOR_NAME`, `FLASK_CONTACT_EMAIL` | Who runs the service and where people can reach you. Required to send email; see [compliance.md](compliance.md). |
| `FLASK_MAIL_*` | Your SMTP details, or leave `FLASK_MAIL_SERVER` empty for now |

All settings are described in [web-app.md](web-app.md#configuration).

## 4. Start the containers

```sh
sudo docker compose up -d --build
sudo docker compose ps            # web should become "healthy" within ~30s
curl -s http://127.0.0.1:8000/healthz   # {"status":"ok"}
```

The image is built on the droplet, so it matches the droplet's CPU architecture.

## 5. Put nginx in front

```sh
sudo cp deploy/nginx/sydsocial-ics.conf /etc/nginx/sites-available/sydsocial-ics
sudo sed -i 's/fixtures.example.com/YOUR.DOMAIN/' /etc/nginx/sites-available/sydsocial-ics
sudo ln -s /etc/nginx/sites-available/sydsocial-ics /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d YOUR.DOMAIN   # gets a certificate, adds HTTPS and the redirect
```

Once `https://YOUR.DOMAIN` works, uncomment the `Strict-Transport-Security` line in the nginx
site and reload nginx again. Certbot renews the certificate automatically.

The nginx site also:

- **Rate-limits per IP:** about 6 sign-ups a minute, and 5 page requests a second with bursts
  allowed. Over the limit, clients get `429`.
- **Adds security headers:** a strict Content-Security-Policy (the app uses no inline scripts
  or styles), `nosniff`, no framing, and a same-origin referrer policy.
- **Hides `/healthz`** from the public.
- **Caps request bodies** at 16 KB.

## nginx in Docker

If nginx already runs in Docker, e.g. in a Compose project next to WordPress with a certbot
container, use this setup instead of steps 2 (nginx and certbot) and 5. The two Compose
projects stay separate and share one Docker network, `proxy`, which nginx uses to reach the
app as `sydsocial-web:8000`.

The pieces:

- **[compose.proxy.yaml](../compose.proxy.yaml)** puts the app's `web` container on the
  `proxy` network.
- **[deploy/nginx/docker/](../deploy/nginx/docker/)** has two files for nginx's `conf.d`:
  - `sydsocial-ics-http.conf`: port 80, the ACME challenge, and the HTTPS redirect;
  - `sydsocial-ics-https.conf`: the site itself. Add it only once the certificate exists.
- **The HTTPS file looks the app up per request** (`resolver 127.0.0.11` and a variable
  `proxy_pass`). If the fixture app is stopped, nginx still starts and your other sites keep
  working; this site returns `502` until the app is back.

Steps, using `fixtures.example.com` for your subdomain and `~/website` for the other Compose
project (adjust both):

1. **DNS:** add an A record for the subdomain pointing at the droplet.
2. **Shared network** (once): `sudo docker network create proxy`
3. **nginx's Compose file:** add the network to the nginx service and declare it as external:
   ```yaml
   services:
     webserver:
       networks:
         - app-network
         - proxy
   networks:
     app-network:
       driver: bridge
     proxy:
       external: true
   ```
   Then `cd ~/website && sudo docker compose up -d`. This recreates the nginx container,
   with a few seconds of downtime.
4. **This app:** set `.env` as in step 3 of the main guide, plus
   `COMPOSE_FILE=compose.yaml:compose.proxy.yaml` and
   `FLASK_PUBLIC_URL=https://fixtures.example.com`, then `sudo docker compose up -d --build`.
5. **Port 80 config:** copy `deploy/nginx/docker/sydsocial-ics-http.conf` into nginx's
   `conf.d` folder (for example `~/website/nginx-conf/`) and replace `fixtures.example.com`.
   The webroot in it (`/var/www/html`) must be the one your certbot container writes to.
   Reload nginx:
   ```sh
   cd ~/website
   sudo docker compose exec webserver nginx -t
   sudo docker compose exec webserver nginx -s reload
   ```
6. **Certificate**, with the existing certbot container (a separate certificate, so the main
   site's is untouched):
   ```sh
   sudo docker compose run --rm certbot certonly --webroot --webroot-path=/var/www/html \
     --email you@example.com --agree-tos --no-eff-email -d fixtures.example.com
   ```
7. **HTTPS config:** copy `deploy/nginx/docker/sydsocial-ics-https.conf` into the same
   folder, replace `fixtures.example.com`, then run `nginx -t` and reload as in step 5.
8. Continue with [Check it end to end](#6-check-it-end-to-end).

Renewal: `certbot renew` renews every certificate in the shared volume, so whatever already
renews the main site (e.g. a cron job running `docker compose run --rm certbot renew` and
then reloading nginx) covers this one too. With `certonly ... -d yoursite` as the certbot
service's only command, nothing renews automatically, for this certificate or the main one.

## 6. Check it end to end

1. Open `https://YOUR.DOMAIN`, paste a team link, download the `.ics`.
2. Subscribe to the feed URL in Proton Calendar ("Add calendar from URL").
3. Sign up for alerts with your own address and confirm. With no mail server configured, find
   the confirmation link with `sudo docker compose logs web | grep confirm`.
4. `sudo docker compose logs scheduler` should show "Fixture check finished" every interval.

## Email

Set `FLASK_MAIL_SERVER`, `FLASK_MAIL_PORT`, `FLASK_MAIL_SECURITY`, `FLASK_MAIL_USERNAME`,
`FLASK_MAIL_PASSWORD` and `FLASK_MAIL_FROM` in `.env`, then
`sudo docker compose up -d` to apply them.

- **DigitalOcean may block outgoing SMTP ports** on droplets, particularly on newer accounts.
  If sending times out, check DigitalOcean's current SMTP policy. Many transactional email
  providers also accept SMTP on port 2525, or you can ask DigitalOcean support to unblock it.
- Set up **SPF, DKIM and DMARC** DNS records for the From domain as your provider describes.
  Without them, alerts are likely to land in spam, and Gmail and Yahoo require them.
- Test with `sudo docker compose exec web flask check-fixtures` after signing yourself up.

## Day-to-day operations

```sh
cd /opt/sydsocial-ics

# Logs
sudo docker compose logs -f web
sudo docker compose logs -f scheduler

# Update to the latest code
sudo git pull
sudo docker compose up -d --build

# Run a fixture check now
sudo docker compose exec web flask check-fixtures

# Alerts were paused by the circuit breaker and the changes are real (or fixed)
sudo docker compose exec web flask check-fixtures --force

# Access or deletion request for an address
sudo docker compose exec web flask find-subscriber someone@example.com
sudo docker compose exec web flask delete-subscriber someone@example.com
```

### Backups

The database lives in the `data` Docker volume. Back it up with a safe online copy, e.g.
nightly from the host's crontab (`sudo crontab -e`):

```cron
15 3 * * * cd /opt/sydsocial-ics && docker compose exec -T web flask backup-db /data/backups/sydsocial-$(date +\%F).sqlite3 && docker compose exec -T web find /data/backups -name '*.sqlite3' -mtime +14 -delete
```

That keeps two weeks of copies inside the volume. To take one off the droplet:

```sh
sudo docker compose cp web:/data/backups/sydsocial-2026-12-06.sqlite3 .
```

DigitalOcean's droplet backups or snapshots also cover the volume, which lives under
`/var/lib/docker/volumes/`.

To restore, stop the app, copy the backup over `/data/sydsocial.sqlite3`, and start it again:

```sh
sudo docker compose stop
sudo docker compose cp ./sydsocial-2026-12-06.sqlite3 web:/data/sydsocial.sqlite3
sudo docker compose start
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `502 Bad Gateway` from nginx | `sudo docker compose ps`: is `web` running and healthy? Then `sudo docker compose logs web`. |
| Web container restarting | Usually a missing `FLASK_SECRET_KEY`, or `FLASK_MAIL_SERVER` set without `FLASK_OPERATOR_NAME`; the log says which. |
| Email links point at `localhost` | `FLASK_PUBLIC_URL` isn't set. |
| No alert emails | `sudo docker compose logs scheduler`; then whether anyone has confirmed (`flask find-subscriber`), and the SMTP settings. |
| "Fixture alerts paused" email, or "Alerts are paused" in the scheduler log | The circuit breaker tripped. See [When alerts are paused](web-app.md#keeping-email-volume-down), then `flask check-fixtures --force`. |
| `429 Too Many Requests` | The nginx rate limits; raise `rate` or `burst` in the site file if they're too tight. |
