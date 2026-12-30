# Put Dwarpal on Vercel

Vercel builds `Dockerfile.vercel` and runs it as a container. Its servers come and go and share no disk or memory, so everything that must last lives in PostgreSQL.

## What you need

| Setting | What it is | Who sets it |
|---|---|---|
| `DATABASE_URL` | A PostgreSQL database. In the Vercel project, open Storage and add one, such as Neon. Vercel fills in this setting | You |
| `DWARPAL_SECRET` | Random text of 32 characters or more. Every key is made from it. If it changes, old audit logs no longer verify | You |
| `GROQ_API_KEY` | For the real agent, on a free model. Make one at [console.groq.com/keys](https://console.groq.com/keys). Without it the site still works, with the scripted agent | You |
| `ANTHROPIC_API_KEY` | Instead of Groq, for Claude. This costs money | You, if you want Claude |
| `PORT` | `8787` | Fixed |

Choose the same region for the database and the functions. Each check writes to the database, so distance makes every step slower.

## Steps

Run these in the project folder. The real agent comes last, so nothing can cost money until the site is known to work.

1. Sign in, and make the project.

   ```powershell
   vercel login
   ```

   ```powershell
   vercel link
   ```

2. Add the database: open the project on vercel.com, then Storage, and create a PostgreSQL database such as Neon. Connect it to the project. This fills in `DATABASE_URL`.

3. Set the port (type `8787` when asked) and the secret.

   ```powershell
   vercel env add PORT production
   ```

   ```powershell
   py -c "import secrets; print(secrets.token_hex(32))" | vercel env add DWARPAL_SECRET production --sensitive
   ```

4. Put it online.

   ```powershell
   vercel deploy --prod
   ```

5. Check it on the real address: run the poisoned invoice and see the calls arrive one by one, approve the large payment with a passkey, and open the audit log.

6. Turn the real agent on. The first command asks for your key and keeps it off the screen.

   ```powershell
   vercel env add GROQ_API_KEY production --sensitive
   ```

   ```powershell
   vercel deploy --prod
   ```

If you use your own domain, set `DWARPAL_PUBLIC_URL` to its full address, such as `https://dwarpal.example.com`. Passkeys and the check against other sites depend on it. The app answers only at that address.

## What visitors may use

With the free model, calls are counted. Groq's free plan allows about 100 a day for the whole site, and a run takes about five.

| Setting | Default | Meaning |
|---|---|---|
| `DWARPAL_DAILY_CALLS` | `95` | AI calls a day, for all visitors together (UTC) |
| `DWARPAL_RUN_CALLS` | `10` | The most one run may make. This many are set aside when a run starts, and the unused ones go back |
| `DWARPAL_VISITOR_RUNS` | `5` | Real AI runs a day for one browser |

With Claude, dollars are counted:

| Setting | Default | Meaning |
|---|---|---|
| `DWARPAL_DAILY_USD` | `2` | All live runs together, for one day (UTC) |
| `DWARPAL_RUN_USD` | `0.30` | The most one run may use. This much is set aside when a run starts, and the unused part goes back |
| `DWARPAL_VISITOR_RUNS` | `10` | Live runs a day for one browser |
| `DWARPAL_ADDRESS_RUNS` | `60` | Live runs a day for one internet address. Keep it high: a whole hall can share one address |
| `DWARPAL_ALLOW_LIVE` | `1` | `0` turns the real agent off at once |

When the day's calls or money are used up, prepared requests go back to the scripted agent and say so. With Claude, also set a monthly spend limit in the Claude Console, as a second lock that does not depend on this code.

## What is different there

- A run stops after four minutes, because Vercel ends a request after five.
- Strict mode does not wait for an approval. It stops, and the approved call runs once you approve it.
- Outside agents cannot connect over MCP. Run Dwarpal yourself for that.
- Everything about a visitor is deleted 14 days after their last change.
- The first visit after a quiet spell takes a few seconds, while a server starts.

## Test it as Vercel will run it

```powershell
$env:TEST_DATABASE_URL = "postgresql://user:password@localhost:5432/postgres"
.venv\Scripts\python -m pytest tests/test_hosted.py
```
