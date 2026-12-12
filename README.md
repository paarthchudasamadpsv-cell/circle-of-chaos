# Circle of Chaos — Vercel build

This folder is a Vercel-compatible FastAPI + browser client version of the fundraiser. It keeps the Streamlit laptop version in the parent folder unchanged. Participants use a phone or computer browser; drawing works with touch, stylus, mouse, or camera. The API runs the same deterministic OpenCV scorer and stores attempts in PostgreSQL. Participant photos are sent for scoring and are not written to the database.

## Free deployment checklist

This setup uses Vercel Hobby plus Supabase Free. **Vercel Hobby is restricted to personal, non-commercial use. A fundraiser may or may not qualify under Vercel's policy; ask Vercel support before relying on Hobby for the event.** If it is not allowed, use the included local laptop mode or a host whose free plan permits your use. [Vercel Hobby plan and restrictions](https://vercel.com/docs/plans/hobby).

1. Create a GitHub repository you control. Extract this folder and upload its contents to the repository root. Do not upload participant CSV exports, secrets, or database files.
2. Create a Supabase account and a Free project. Save the database password.
3. In Supabase, open **Connect** and copy a PostgreSQL connection string using the **Session pooler**. Replace its password placeholder with the password you set. Keep this string private.
4. In Vercel, import the GitHub repository. Choose the Hobby plan only if the fundraiser use is permitted. Vercel should detect FastAPI from `requirements.txt` and `api.py`.
5. In Vercel project **Settings → Environment Variables**, add these for Production:
   - `DATABASE_URL` — the Supabase PostgreSQL connection string (include `sslmode=require` if Supabase shows it).
   - `CODATA_ADMIN_PIN` — a unique staff PIN with at least four characters.
   - `CODATA_SESSION_SECRET` — a long random secret (at least 32 random characters).
6. Deploy. Vercel will provide an HTTPS address such as `https://your-project.vercel.app`. Open that address on Android, iOS, Windows, and macOS browsers.
7. Open **Staff**, enter the PIN, and adjust the event name, entry fee, component weights/tolerances, refund bands, chocolate threshold, or staff PIN in **Event settings & scoring policy**. Export entries from the dashboard.

The API creates its PostgreSQL tables on first use. Do not set `DATABASE_URL` to a local SQLite file on Vercel: function filesystems are not an appropriate persistent database. Database credentials stay server-side in Vercel environment variables.

## Free-tier limits

- Supabase Free projects can be paused after a week with too little database activity. Restore them in the Supabase dashboard if that happens. Free projects also have limited database capacity and no downloadable database backups, so export CSVs frequently. [Supabase project pausing](https://supabase.com/docs/guides/platform/free-project-pausing) · [Supabase pricing/limits](https://supabase.com/pricing).
- Vercel Hobby has function/time/resource limits and is not a paid uptime guarantee. The image is resized in the browser and compressed before upload; Vercel's standard function request/response payload limit is 4.5 MB. [Vercel Function limits](https://vercel.com/docs/functions/limitations).
- If free-tier limits, account policy, or Supabase pausing are unacceptable, free hosting cannot guarantee dependable event-day uptime. Test the deployed site on several phones before the event and keep the Windows laptop app as a same-Wi-Fi fallback.

## Local technical checks

The parent project's `self_test.py` checks refund boundaries and synthetic shape-processing behavior. Those tests are technical only and do not establish real-world scoring calibration. The hosted API itself requires the packages in this folder's `requirements.txt`; installing them is part of Vercel deployment.
