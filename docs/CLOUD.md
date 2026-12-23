# Putting Milao online

There are two very different things to put online: a demo for people to try, and a real shop. They never share a database, and Milao refuses to start if they do.

## A public demo, free

[Render](https://render.com) reads `render.yaml` and does the rest.

1. Put this folder in a GitHub repository.
2. On Render choose **New > Blueprint** and pick the repository.
3. When it says *Live*, open the link.

Good to know:

- Render's free server sleeps after 15 minutes without a visitor. The next visitor waits a minute or two while it wakes and makes a new invented shop. Open the link yourself shortly before you show it to somebody.
- Visitors share the four demo accounts, so passwords, two-step sign-in and people cannot be changed.
- There is no database to pay for or to expire, and nothing real to lose.

Any other host that runs a Dockerfile works the same way. Set `MILAO_PUBLIC_DEMO=1`, and `MILAO_PROXY_HOPS=1` if the host puts its own https in front. Milao listens on the port in `PORT`, or 8000. `/api/ready` answers when it is well.

## A real shop, on your own server

You need a small Linux server with Docker (2 GB of memory, most of it only while building), and a web address that points to it.

1. Copy the project there, and `.env.example` to `.env`.
2. Make a key, and keep a second copy of it away from the server:

   ```
   docker compose run --rm --no-deps app milao keys
   ```

3. Fill in `.env`:

   ```
   MILAO_DEMO=0
   MILAO_ENCRYPTION_KEY=the key you just made
   POSTGRES_PASSWORD=long, letters and digits only
   MILAO_DOMAIN=milao.yourshop.com
   MILAO_HOSTS=milao.yourshop.com
   MILAO_PROXY_HOPS=1
   ```

4. Start it, then make yourself the owner:

   ```
   docker compose --profile https up -d --build
   docker compose exec app milao add-user you@yourshop.com "Your name" owner
   ```

5. Open `https://milao.yourshop.com`, sign in, and switch on two-step sign-in in Settings.

The https certificate is fetched and renewed by itself. Your contracts with providers go in a copy of `backend/milao/providers.toml`; point `MILAO_PROVIDERS` at it.

If the demo has already run on that server, remove its database first with `docker compose down --volumes`. **That erases everything in it**, so never do it to a real shop.

## Backups in the cloud

Any S3-compatible store will do: AWS S3, Cloudflare R2, Backblaze B2, MinIO. Fill in the `MILAO_BACKUP_...` and `AWS_...` lines in `.env`, then try it:

```
docker compose exec app milao backup --cloud
```

To do it every night at 2, add this to the server's `crontab -e`:

```
0 2 * * * cd /path/to/milao && docker compose exec -T app milao backup --cloud
```

The file is encrypted before it leaves, with the same key. To bring one back, start with an empty database and run `milao restore <file>`. The same file moves a shop from SQLite on one computer to PostgreSQL in the cloud. Try a restore once before you need it.

## A database somebody else runs

Neon, Supabase, Amazon RDS, Google Cloud SQL and others all work: put their address in `DATABASE_URL`. Several copies of Milao can share one PostgreSQL database; only one reconciles at a time.

## Watching it

- `/api/health` says the program is up; `/api/ready` says the database answers too.
- `/api/metrics` is for Prometheus. It answers only to `MILAO_METRICS_TOKEN`, sent as a bearer token.
- Logs are one JSON object per line on standard output, with no customer data in them.

## What has and has not been tried

The steps inside the Dockerfile were run one by one on Windows, and the result started and answered. GitHub Actions builds and starts the Docker version on every change. Cloud backup was tested against a stand-in for S3. Milao has not yet run on a live server.
