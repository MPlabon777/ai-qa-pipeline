# Getting started: no technical background needed

This guide gets the tool running on your computer and explains what you are looking at. You don't need to know how to code. If you can install an app and open a file, you can do this.

## What is this?

Software teams run hundreds of automatic tests. When some of them fail, someone has to work out what went wrong, how serious it is, and whether it is safe to release. That usually takes hours.

**qa-ai does that sorting for you.** It reads the test results, and for every failure it tells you:
- **What kind of problem it is:**
  - a real bug in the product
  - a broken test
  - a random hiccup ("flaky")
  - a problem with the network or servers
- **How serious it is:** S1 (most serious) to S4 (minor), based on which part of the product is affected.
- **Whether to release:** 🟢 **SHIP**, 🟡 **CONDITIONAL** (fine, but review some things) or 🔴 **HOLD** (don't release yet).

It also drafts the bug tickets (Jira), so nobody has to write them by hand.

To show this working, the project includes a **demo**: 45 automatic tests against three public practice websites that were built *with bugs on purpose*, for people learning software testing. So some tests are supposed to fail. That's how you see the tool catch real bugs.

## What you'll see

**1. A browser that tests the websites by itself.** It opens pages, logs in, adds products to a cart and checks out, like a very fast, very careful person.

![The test browser working on a practice shop](images/04-test-browser.png)

**2. The test results** scrolling past: green PASSED and red FAILED.

![Test results in the terminal](images/05-test-run-output.png)

**3. A report that opens in your browser.** The verdict comes first, then the most serious problems.

![Report: verdict and top risks](images/01-report-verdict.png)

**4. For every failure, the "why":** how serious it is, how that was worked out, and how to reproduce it.

![Report: a failure explained](images/02-report-why.png)

**5. Evidence.** When a website test fails, it saves a picture of the screen at that moment. Here the cart shows each line total as **$00.00**, although the prices are $12.01 and $48.41. That's a real bug the test caught.

![Screenshot evidence of the cart bug](images/03-bug-evidence-cart.png)

**6. The same thing on GitHub, automatically after every change** (proof it works, not just on one computer). Every run installs the tool, runs the tests, explains the failures and gives the verdict. Here it passed (green tick) and flagged **Release gate: HOLD**, because the demo websites contain serious planted bugs. See all runs in the **[Actions tab](https://github.com/MPlabon777/ai-qa-pipeline/actions)**.

![A GitHub run: success, with the HOLD verdict](images/06-github-actions.png)

## Try it yourself in about 10 minutes (Windows)

### Step 1: Install Python (one time)
Python is the free program this tool runs on.
1. Go to **https://www.python.org/downloads/** and click the big yellow **Download Python** button.
2. Open the downloaded file. **On the first screen, tick "Add python.exe to PATH"** at the bottom. This matters!
3. Click **Install Now** and wait until it says it was successful.

### Step 2: Download this project
1. On the project's GitHub page, click the green **Code** button, then **Download ZIP**.
2. Find the ZIP in your Downloads folder, right-click it, and choose **Extract All…**, then **Extract**.

### Step 3: Run the demo
1. Open the extracted folder (`ai-qa-pipeline-main`).
2. Double-click **`run-demo.bat`**.
   - If Windows shows **"Windows protected your PC"**, click **More info**, then **Run anyway**. This appears for any downloaded script.
3. A black window opens and shows its progress in four steps:
   1. **Installing:** about 2-5 minutes, only the first time.
   2. **Running 45 tests:** a browser window opens and you can watch it work. About 4 minutes.
   3. **Explaining the failures.**
   4. **Opening the report** in your web browser.
4. When it says **Done**, press any key to close the black window.

### Step 4: Read the report
- **The big box at the top** is the verdict. For the demo it's 🔴 **HOLD**, because the practice websites contain serious bugs, for example a page that shows users' password data.
- **Top risks** lists the most serious problems first.
- **The table** lists every failure, most serious first:
  - **Severity:** S1 is most serious, S4 is minor.
  - **Category:** what kind of problem it is (see the word list below).
  - **Same cause:** failures that share one root cause, so they get one ticket.
  - **Jira:** whether a ticket was drafted.
- **Click "why"** on any row for the explanation, and click **screenshot** to see what the browser saw.

Every time you run it, you should get the same result: 45 tests, about 20 passed and 25 failed (the bugs). That consistency is how you know the failures are real and not random.

### On a Mac
1. Install Python from python.org.
2. Download and unzip the project.
3. Open **Terminal** (press Cmd+Space and type Terminal), type `bash ` (with a space after it), drag the **`run-demo.sh`** file into the window, and press Enter.

## Check any website, with no tests at all

Don't have automatic tests? qa-ai can check a website for you.
1. **Double-click `scan-a-website.bat`** in the project folder.
2. **Type the website address** (for example `https://example.com`) and press Enter.
3. Wait about two minutes. A test browser opens up to 20 pages of the site, one after another.
4. **The report opens.** It's the same kind of report as in the demo, about that website.

**What it checks on every page:** that the page opens properly (not an error page or a blank page), that every link works, that pictures load, that it fits a phone screen, that it loads in reasonable time, and some basics for search engines (a title, a main heading, a short description) and for people with disabilities (pictures described in words, buttons and form fields with names).

**It only looks, it never touches.** It doesn't fill in forms, press buttons, log in or buy anything, and it never leaves the website you typed. Pages that need a login are skipped. **Only scan websites you own or are allowed to test,** such as your company's site with permission.

**What it can't tell you:** whether the site does the *right thing* (for example, charges the right price). It finds broken things, not wrong business rules. Your developers' own tests are for that.

![Scan report: a broken link and a missing image found on a practice shop](images/07-scan-report.png)

## Check your own team's test results

You don't need to run the demo tests. qa-ai can read results from the tests your developers already have.
1. Ask a developer for the **test results file in "JUnit XML" format**. Almost every testing tool can produce one, and it ends in `.xml`.
2. **Drag that file onto `check-my-results.bat`** in the project folder.
3. The report opens. It's the same kind of report as in the demo, but about your product.

**To make it match your product,** a team lead or developer edits `qa-ai.toml` and lists what matters most. For example, "payments" and "login" get importance 5, and "page colours" gets 1. The tool then ranks your failures by what matters to your business. Running `qa-ai init` in the project folder writes a starter `qa-ai.toml` with comments.

## Optional extras (ask whoever manages your tools)

| You want | What's needed | Where it goes |
|---|---|---|
| Smarter explanations from AI (Claude) | An Anthropic API key | Copy `.env.example` to `.env` and paste the key after `ANTHROPIC_API_KEY=` |
| Bug tickets created in Jira automatically | Jira address, user email, API token, project key | The `JIRA_...` lines in `.env` |
| A message in Slack or Microsoft Teams | A webhook link from Slack/Teams | `SLACK_WEBHOOK_URL=` or `TEAMS_WEBHOOK_URL=` in `.env` |

Without any of these, everything still works. It uses built-in rules instead of AI, and saves ticket drafts to a file instead of creating them.

**Privacy:** before anything is sent to the AI, Jira or chat, passwords, keys, email addresses and card numbers are automatically blanked out. Details are in [SECURITY.md](../SECURITY.md).

## Words you'll see

| Word | Meaning |
|---|---|
| **Test** | An automatic check, such as "can a user log in?". It passes or fails. |
| **Product bug** | The website or app does something wrong. This needs a developer. |
| **Broken test** | The check itself is out of date, for example the page changed and the test didn't. The product may be fine. |
| **Flaky** | Fails sometimes and passes other times. Usually timing. Re-run it. |
| **Environment** | The network, a server or the computer had a problem. Re-run it later. |
| **S1-S4** | How serious: S1 is the most serious (blocks a release), S4 is minor. |
| **SHIP / CONDITIONAL / HOLD** | Release verdict: go / go but review some things / don't release yet. |
| **JUnit XML** | The standard file format testing tools use to save their results. |

## If something goes wrong

| You see | Do this |
|---|---|
| "Python is not installed (or not on PATH)" | Reinstall Python and **tick "Add python.exe to PATH"**, then run the file again |
| "Windows protected your PC" | Click **More info**, then **Run anyway** |
| The black window closes immediately | Right-click `run-demo.bat`, choose **Edit** to check it's the real file, or run it from a PowerShell window to see the message |
| Many tests fail with "network" or "environment" | Check your internet connection and run again. Company networks sometimes block the practice websites |
| Some tests show "skipped" with "bot-protection" | One practice site blocks some networks (for example cloud servers). That's expected and not a failure |
| The report doesn't open | Open `output\triage\triage_report.html` in the project folder yourself |

Still stuck? Open an issue on the project's GitHub page, describe what you did, and paste the last lines of the black window.
