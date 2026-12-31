# Menu entries for BUA and SBUA

To offer this add-on in their menus, the entry goes into the `apps` list of `app/apps_x86.json` in
[BUA](https://github.com/batocera-unofficial-addons/batocera-unofficial-addons) (`bua.json`) or
[SBUA](https://github.com/KevoBato/sbua) (`sbua.json`, with the date it is added). Their Updater also needs a line in
`app/updater/sources.json`:

    "AnyPS5 on Batocera": ["branch rmach89/anyps5bato@main", "github boykopovar/AnyPS5"]

Both projects ask for evidence that an addition works.
