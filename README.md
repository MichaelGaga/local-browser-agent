# Local Browser Agent

A free AI that drives a web browser for you, running on your own graphics card.
You type a job, it opens its own browser, clicks and types its way through, and gives you the answer.

## Start it
1. Double-click **Build EXE.bat** (once, about 5 minutes). It puts **Local Browser Agent** on your desktop.
2. Open it. The pop-up guide takes it from there.

First run downloads about 9 GB (llama.cpp, the Fara model, and the agent's own browser).
It resumes if your internet drops.

You need: Windows, an NVIDIA card, Python (python.org, tick "Add to PATH") and Git (git-scm.com).

## Using a PC on your network (Ollama)
On first open, pick **On another PC on my network** and type that PC's address (e.g. `10.0.0.20`).
Press **Check**. This laptop then only gets the agent's browser (about 150 MB).

On the PC with the graphics card, Ollama has to accept network connections: turn on
**Expose Ollama to the network** in Ollama's settings (or set `OLLAMA_HOST=0.0.0.0` and restart Ollama).

The app downloads the model on that PC for you. To do it by hand instead:

    ollama pull hf.co/bartowski/Fara1.5-9B-GGUF:Q6_K

The app then makes a copy called `fara-agent` with 32K working memory, and checks the model
can see pictures. If Ollama can't run Fara's vision part, run this app on that PC instead,
pick **This PC**, tick **Share this PC's model on my network**, and on the laptop use the
address it shows (it ends in `:5077`).

## Tested end to end (0.6.1)

A full review of the code, then the installed app used start to finish with real clicks (`tools/full_run.py`, run
by the "Full run" workflow), and once more with the real Fara model. What changed:

- Leads: a spreadsheet open in Excel no longer stops a batch. The new leads wait beside it and go in by themselves
  once it's closed.
- Sign-in pop-ups ("Continue with Google") show in the app and hand back to the page behind them.
- Recording never writes down a password, a one-time code or a card number.
- If the agent's browser closes, the app says so and has an "Open it again" button. A job or an address given while
  it's still opening starts by itself.
- A stray Enter no longer says yes when the agent asks before buying or sending something.
- `localhost` and addresses on your own network open as pages, not as a web search.
- Settings are saved so a crash can't wipe them, and a damaged file is kept as `config.damaged.json`.

## New look (0.6.0)

Five pages down the left side instead of one crowded window. Everything from before is still here.

- **Drive:** the browser, with a sign over it that says who's driving. Blue is the agent, green is you,
  yellow is your turn, red is recording. The job box, quick jobs, steps and answer are beside it.
  Click a step to see what the agent saw; it stays up until you press **Back to the live page**.
- **Jobs:** the ready-made jobs, your saved jobs (now up to 8) and your recordings, each with its
  Run, Edit and Delete buttons in view.
- **Leads:** the leads batch. Every suburb is on the page to tick, progress shows while it runs, and
  your spreadsheets are listed with how many leads each has.
- **History:** every past job with its answer and pictures. Search them, run one again or delete it.
- **Settings:** all in view, nothing changes until you press **Save settings**. New: how many steps a
  job can take (it was always 40), and buttons that open the folders your files are in.
- Problems (say the other PC is off) show in a bar with **Try again** instead of a pop-up.
- **Ctrl+Enter** in the job box runs the job.

For whoever works on the code: the look is in `lba/ui/theme.py`, each page is its own file in `lba/ui`,
and pushing to a `look/...` branch photographs every page on Windows (`tools/screens.py`).

## Updates itself (0.5.3)

- The app checks for a newer version when it opens. Press **Update now** and it installs, then opens
  again. Settings, recordings, sign-ins and leads are kept. **Check for updates** is at the bottom left.
- Jobs aren't cut off: it waits until nothing is running.

## Windows installer (0.5.1)

- The download page now has **Local-Browser-Agent-Setup.exe**. Run it: it installs the app for
  your Windows user (no admin pop-up), adds a Start menu and desktop shortcut, and lists it in
  Settings > Apps for uninstalling. A newer Setup installs over the old one.
- Your settings, recordings and leads live in their own folders, so updating or uninstalling
  keeps them.
- The zip is still there for anyone who'd rather unzip and run.

## Teach by showing (0.5.0)

- Press **Record** above the browser, then do the job yourself in the page. Each click,
  typing and scroll is written down by which button or box you used, not where it was on screen.
- Press **Stop recording**. Tap the words you typed (a trade or suburb is tapped for you) to
  make them fill-ins, name it and Save. It joins your quick jobs with a **▶**, and the Jobs page.
- Press it, pick the fill-ins (several suburbs? split them with commas) and it replays each
  one straight away, with no model: about 7 seconds a suburb on Google Maps.
- A Maps recording asks one question of the last page (which businesses have no website) and
  saves the leads to the same spreadsheet folder as the batch.
- If a site changes and a button can't be found, the agent does just that one step and the
  recording learns the new button.

## Leads batch and new icon (0.4.9)

The Leads page asks for a trade, the suburbs to cover (all ticked to start) and how
many per suburb, then runs one short leads job per suburb, one after another, with no clicks.
Every business with no website goes into one spreadsheet (CSV, opens in Excel) in
Documents/Local Browser Agent leads, one file per trade. A business already in the file (same
phone, or same name when no phone) is never added twice, even in a later batch. Stop ends the
batch; two failed jobs in a row stop it too. The app has a new blue arrow icon.

## Faster leads job (0.4.8)

The leads job no longer reads Google Maps by eye. It scrolls the results list, then uses Fara's
"read the page" step to read the list as text, so names and phone numbers come out exactly as
written. Page text is also shorter now: long web addresses are cut to their first part and
pictures are dropped (lba/pagetext.py), so about twice as much of a page fits in what Fara reads.
A "read the page" answer can now be up to 3,000 characters (Fara keeps 1,000 by default).

## Leads job drop-downs (0.4.7)

The leads job now has drop-down lists: 50 trades, 31 Gold Coast suburbs and how many (1, 3, 5 or 10).
You can still type your own. It opens the Google Maps search straight from a web address, so it
no longer gets stuck clicking the search box.

## When a job runs out of steps (0.4.6)

A job gets 40 steps. If it runs out, the agent now stops, sums up what it found so far and says
what's missing, and the answer starts with "Ran out of steps". (Before, the answer was just its
last click.) The leads job now picks the trade from a list and reads the Google Maps results list
instead of opening every business, so it gets through far more in 40 steps.

## Quick jobs (0.4.5)

Under the job box is a list of one-click jobs. Press one, fill in any blanks (most come filled in),
and press Run it.

- **Gold Coast leads:** businesses on Google Maps with no website, with their phone numbers. You pick
  the trade; the area starts as Gold Coast and can be any suburb.
- **Fight-week check:** cancelled bouts, late replacements and missed weight for a UFC card, from Tapology.
- **Odds snapshot:** reads the current odds for one fight. It never signs in or bets.
- **Fighter facts:** record, height, reach, stance and last 3 results from UFCStats.

**Save this job** keeps whatever is in the job box as a starred quick job.
Delete one on the Jobs page, or right-click it.

## Page zoom and time taken (0.4.4)

- **Zoom:** the − 100% + buttons next to the address bar zoom the page, like Ctrl+ in
  Chrome. In the pane, Ctrl+scroll, Ctrl+plus, Ctrl+minus and Ctrl+0 do the same.
  The zoom stays on for every page and is remembered next time. The agent sees the
  zoomed page too, so zoomed in it sees less of each page at once.
- **Time taken:** when a job ends, the Drive page and the answer window say how long
  it took, for example "Took 1 min 23 sec".

## Chrome itself in the left pane (0.4.3)

On Windows the left pane now shows Chrome's own window, drawn there by Windows
itself (the same trick Alt+Tab uses). It updates the moment Chrome does, so taking
control feels like using normal Chrome. Your clicks and keys still go to the page the
same way as before, and the agent still sees the same 1440x900 page.

- The sign above the page says who is driving.
- It needs a screen of about 1920x1080 or more (Chrome holds the whole 1440x900 page
  in its hidden window). If the screen is smaller, or Windows won't draw it, the
  pane quietly goes back to the live picture from 0.4.
- To use the live picture anyway, untick "Show Chrome itself in the pane" in Settings.
- The log file says which one the pane is using.

## The answer window (0.4.2)

When a job ends, the answer opens in its own window. The text is on the left. On the
right is the page as the job ended, with every step's picture in a strip under it.
Click a picture to see it big, double-click to open it full size, or copy or save it.
Press **Open answer** on the Drive page to bring it back.

## The browser in the left pane (0.4)

- It's a real browser you can click, scroll and type in. It stays open between jobs, so you can sign in to sites once and the agent uses them.
- It uses your installed Google Chrome with its own profile (your own Chrome profile isn't touched). If Chrome isn't installed, it uses the browser the app downloaded.
- While the agent works, click the page or press **Take control** to step in. Press **Hand back** and it carries on, looking at the page fresh.
- If a page asks you to prove you're human (Google's "unusual traffic" page, a reCAPTCHA, a Cloudflare check), the agent stops and hands it to you. It never tries those itself.
- Right-click menus and file-picker windows don't show in the pane. Tick "Also show the browser in its own window" in Settings for those.

## What's inside
- **Model:** Microsoft Fara 1.5 9B at 6-bit (MIT licence), made for driving browsers.
- **Runner:** llama.cpp, started hidden in the background, stopped when you close the app.
- **Memory cap:** the model is kept under 12 GB of graphics memory (change it in Settings).
  If it goes over, the app restarts it with less working memory.
- **Agent:** Microsoft's own Fara loop with Playwright. It stops and asks before buying, sending or booking anything.
- **Sign-ins:** the agent's browser keeps its own profile, so a site you sign in to there stays signed in.

## Where things are
Everything lives in `%LOCALAPPDATA%\Local Browser Agent`: the model, the browser, and a `runs`
folder with every screenshot and step of every job. Delete that folder to start over.
