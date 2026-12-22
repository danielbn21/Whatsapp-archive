# WhatsApp Archive
WhatsApp Archive is a self-hosted Progressive Web App (PWA) for browsing and searching your Android WhatsApp backups on your own server. 

Its interface has a look and feel similar to WhatsApp: a two-pane layout like WhatsApp Desktop on a computer, and a single-screen layout like the mobile app on a phone. You can read your chats, search messages, view and download shared media, and manage and merge multiple backups, all in a read-only archive. 

It runs in Docker and uses [wa-crypt-tools](https://github.com/ElDavoo/wa-crypt-tools) to decrypt backups and [WhatsApp Chat Exporter](https://github.com/KnugiHK/WhatsApp-Chat-Exporter) to extract chats and media.

## 1. Back up on Android
WhatsApp > Settings > Chats > Chat backup > End-to-end encrypted backup.
Choose the **64-digit key**, save it, then tap Back up.
`Databases/msgstore.db.crypt15` must exist (`.crypt14` will not work).

## 2. Copy files straight to the server (no zip)
On the phone the folder is `Android/media/com.whatsapp/WhatsApp`.
Copy it to your computer, then to the server, inside this project:

    data/import/android-final/
      Databases/msgstore.db.crypt15
      Backups/wa.db.crypt15      (optional, contact names)
      Media/                     (whole folder, names unchanged)

Example, run from inside your local `WhatsApp` folder:

    ssh user@server mkdir -p chat-archive/data/import/android-final
    rsync -av Databases Backups Media user@server:chat-archive/data/import/android-final/

Each subfolder of `data/import` appears as its own backup.

## 3. Start
    cp .env.example .env      # set a long APP_PASSWORD
    docker compose up -d --build
On the server it is at http://localhost:8000. Any username works with your password.
Choose the backup, enter the key, tap **Import**. It runs in the background. The key is not saved.
Importing needs internet access once, to download the page styling.

### Adding files later
You can import the database alone first. Afterwards open Settings, tap **Add files** on that backup,
upload contacts or media (folder or zip), then tap **Re-index**. The key is only needed again if you
added a database file (`msgstore.db.crypt15` or `wa.db.crypt15`). Merged backups can't take files:
add them to one of the original backups and merge again.

## 4. HTTPS
Point your own tunnel or reverse proxy at port 8000 on this server.
Installing as an app needs HTTPS. Do not forward port 8000 to the internet directly.

## 5. Install on devices
iPhone: Safari > Share > Add to Home Screen. Android/desktop Chrome: Install app.

## Updating the tools
Change the exporter version in `Dockerfile`, then run `docker compose build --no-cache` and `docker compose up -d`.
Press Re-index to rebuild the pages.

## Safety and problems
- Keep your original files elsewhere. `data/library` holds your **unencrypted** messages.
- Media is served from `data/import`, so do not delete it after importing.
- Import fails: check the key, and that the file copy finished.
- Backup not listed: check the folder layout above, then reload.
- Other errors: `docker compose logs <your service name>`.

## Contact names
Export your contacts from Google Contacts as a `.vcf` file and save it as
`data/import/<backup>/contacts.vcf`, then press Re-index. Numbers saved without
a country code are treated as +972.

## Acknowledgements
This app is a wrapper around the work of others. Thank you to the authors and contributors of:

- [wa-crypt-tools](https://github.com/ElDavoo/wa-crypt-tools) by ElDavoo, which decrypts the WhatsApp backups.
- [WhatsApp Chat Exporter](https://github.com/KnugiHK/WhatsApp-Chat-Exporter) by KnugiHK, which reads the decrypted databases and extracts chats and media.
- [Flask](https://github.com/pallets/flask) and [Gunicorn](https://github.com/benoitc/gunicorn), which run the web server.

Each project remains under its own license. This project is not affiliated with WhatsApp or Meta.

