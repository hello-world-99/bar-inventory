# Help screenshots

The pictures of the Help page (`src/help/img/*.webp`, listed in `src/help/images.ts`) are taken from a **demo install of
their own**, filled with made-up data: never from the bar's database or its copy (owner, reply 532; reviewer, 533).

1. Start an empty install on another port, with its own compose project (its own database volume) and an admin
   password of your choosing: `INITIAL_ADMIN_USERNAME=admin INITIAL_ADMIN_PASSWORD=... HTTP_PORT=8091 COOKIE_SECURE=false
   docker compose -p cinderhelp up -d --build --no-deps db backend web`. Start over with `docker compose -p cinderhelp down -v`.
2. Fill it: `HELP_PASSWORD=... python frontend/scripts/help/seed.py http://127.0.0.1:8091`. It refuses an install that
   already has users or documents.
3. Take the pictures, in a throwaway container (Chromium, playwright-core and sharp are not the app's dependencies):

   ```sh
   docker run --rm -e HELP_PASSWORD=... -v "$PWD/frontend/scripts/help:/tool:ro" -v "$PWD/frontend/src/help/img:/out" \
     -e HELP_OUT=/out -v help-shots-nm:/w node:22-alpine sh -c \
     "apk add --no-cache chromium font-noto && cd /w && npm i --no-save playwright-core sharp && cp /tool/shots.mjs . && node shots.mjs"
   ```

   It prints each picture's size and stops at one over 100 KB; `src/help/images.ts` holds their dimensions (1200×760 for a computer, 390×780 for a phone).
4. Look at every picture before committing: made-up names only, no e-mail, IP or server address. `npm test` checks that
   `img/` holds only webp files and exactly the pictures the guide names.

A screen changed? Recreate the install (1, 2) and run step 3 again; to retake some pictures only, add `-e HELP_ONLY=menu,team`.
