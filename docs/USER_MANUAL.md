# Scholarship Review Assistant: User Manual

This manual explains what the app does, who uses it, and exactly what to click. It also has a
15-minute walkthrough using sample data, so you can see every screen without inventing anything yourself.

> **For whoever is adding screenshots:** save each image in `docs/images/` using the exact file name
> shown in the picture links below (for example `images/01-sign-in.png`). The links already point to
> those names, so nothing else needs editing. A checklist of every screenshot is at the end
> ([Section 10](#10-screenshot-checklist)). Until an image is added, GitHub shows its description text instead.

**Contents**

1. [What this app does](#1-what-this-app-does)
2. [What the AI does, and what it does not do](#2-what-the-ai-does-and-what-it-does-not-do)
3. [Getting started](#3-getting-started)
4. [Try it with sample data (15-minute walkthrough)](#4-try-it-with-sample-data-15-minute-walkthrough)
5. [Guides by role](#5-guides-by-role)
6. [What the statuses mean](#6-what-the-statuses-mean)
7. [Messages you may see](#7-messages-you-may-see)
8. [Rules the system enforces](#8-rules-the-system-enforces)
9. [Not in this version](#9-not-in-this-version)
10. [Screenshot checklist](#10-screenshot-checklist)

---

## 1. What this app does

A foundation or school has a limited scholarship budget and many applicants. This app helps a team
review the applications **fairly, within budget, and with a record of every decision**.

The flow, start to finish:

1. An **applicant** submits an application.
2. The **committee** runs an automatic **eligibility check** against rules the committee set.
3. The committee **assigns reviewers**. Reviewers with a declared conflict of interest are never chosen.
4. Each assigned **reviewer** scores the application. They see it with identifying details hidden.
5. The committee compares the scores and generates an **award plan** that never exceeds the budget.
6. The committee **approves** the plan. Every decision is digitally signed.
7. The committee **publishes** the awards. A public page shows only the award reference, programme and amount.
8. An applicant who was not funded can **appeal**, and the committee decides the appeal.

### Who does what

| Role | What they can do | Cannot do |
|---|---|---|
| **Applicant** | Register, apply, track their own applications, appeal a rejection | See anyone else's application |
| **Reviewer** | Score the applications assigned to them (details masked) | See names or contact details, change a submitted score |
| **Committee** | Set up scholarships, run checks, assign reviewers, compare scores, make and approve award plans, publish, decide appeals | Score applications |
| **Admin** | Create users, declare conflicts of interest | Make any decision about an application |
| **Public visitor** | Look up published awards with a scholarship ID | Anything else |

![Overview of the five roles, optional diagram](images/00-roles-overview.png)

---

## 2. What the AI does, and what it does not do

**What you will see on screen:** one AI feature. On the committee's application detail panel there is
a box called **"suggestions (never used for any decision)"**. It shows a suggested **category**,
**priority** and **confidence** for the application, produced by a small classifier that reads the
applicant's personal statement. If the classifier is not confident enough, the box says
*"No suggestions available. Review manually."*

![The advisory suggestions box on the committee screen](images/25-advisory-suggestions.png)

**What exists but has no screen yet:** the back end can accept uploaded documents (transcripts, income
certificates), read them with OCR and ask Gemini to pull out fields such as GPA and income. The
project specification includes an upload screen for applicants, but it **has not been built into the
web pages yet**, so there is no upload button. For now applicants only tick which documents they
*can* provide. The applicant form still carries the old note "Document upload is not part of this
version," which is out of date.

**What the AI never does:** it does not decide eligibility, assign reviewers, score anyone or
allocate money. Eligibility comes from the committee's rules, scores come from human reviewers, and
awards come from the committee's approval.

---

## 3. Getting started

### Addresses

You need the **web address of the site** (the frontend). Ask whoever set it up. Everything below
happens in the browser. You never need the technical address of the server behind it.

### Accounts

- **Applicants** create their own account on the sign-in page.
- **Reviewers, committee members and admins** are created by an admin (Section 5.4).
- Passwords must be **at least 12 characters**.
- After **5 wrong passwords** an account is locked for **15 minutes**.
- You stay signed in for **60 minutes**. After that you are sent back to the sign-in page. Sign in again.
- Use **Log out** (top right) when you finish, especially on a shared computer.

### Sign in or create an applicant account

1. Open the site. You land on the **Sign in** page.
2. Existing users: enter email and password, then click **Sign in**.
3. New applicants: use the lower form, **New applicant? Create an account**, enter an email and a
   password (12+ characters), then click **Create applicant account**. You are signed in straight away.

![Sign-in page with the create-account form below it](images/01-sign-in.png)

After signing in you are taken to the page for your role. The link **Public award list** at the top
is available to everyone.

---

## 4. Try it with sample data (15-minute walkthrough)

The app starts empty. To see every screen quickly, load invented sample data.

### Load the sample data (once, by whoever runs the server)

On the machine that runs the app:

```
docker compose run --rm api python scripts/seed_sample.py --base-url http://api:8000
```

It is safe to run twice. Full details are in the README, section 9. It creates:

| Role | Email | Password |
|---|---|---|
| Committee | `committee@sample.test` | `Sample-Passw0rd!` |
| Reviewers | `reviewer1@sample.test` to `reviewer5@sample.test` | `Sample-Passw0rd!` |
| Applicants | `applicant01@sample.test` to `applicant10@sample.test` | `Sample-Passw0rd!` |

It also creates one scholarship, **Sample Merit Scholarship** (budget 100000), and 8 applications:
5 eligible and 3 ineligible (low GPA, income too high, no transcript). Reviewers are already assigned
and have already scored the 5 eligible applications. One application has a wide disagreement between
its two reviewers on purpose. **Applicants 09 and 10 have no application yet**, so you can submit one
yourself.

### Walkthrough

**Step 1. Look around as the committee.** Sign in as `committee@sample.test`. Under
**1. Scholarship**, "Sample Merit Scholarship" is selected. Under **2. Applications** you will see
5 applications marked `reviewed` and 3 marked `ineligible`.

![Committee page with the sample scholarship and application list](images/06-committee-overview.png)

**Step 2. See why someone was refused.** Click **View** on an `ineligible` application. The detail
panel shows the eligibility result and the reason, such as "GPA must be at least 3.5".

![An ineligible application with its reasons](images/11-ineligible-detail.png)

**Step 3. Read the score comparison.** Scroll to **3. Score comparison**. Each row shows both
reviewers' weighted totals, the mean, the spread, and **FLAGGED** where the reviewers disagreed by more
than the threshold.

![Score comparison table with one flagged row](images/17-score-comparison.png)

**Step 4. Generate the award plan.** Under **4. Award plan** click **Snapshot scores and generate
award plan**. A status line shows the job running, then finishing. A plan appears, ranked by score.
The five eligible applicants asked for 25000 each (125000 in total) but the budget is 100000, so the
plan funds the top four and the fifth is **not funded**. This shows the budget limit working.

![Award plan table showing funded and unfunded applications](images/18-award-plan.png)

**Step 5. Approve the plan.** Click **Approve this plan**. A green message says how many decisions
were signed. Funded applications become `approved`. The unfunded one becomes `rejected`, with a reason
recorded.

![Plan approved message](images/19-plan-approved.png)

**Step 6. Publish.** Click **Publish approved awards**. The message gives a link ending in
`public.html?s=...`. The long code after `s=` is the **scholarship ID**.

![Publish confirmation message with public link](images/20-published.png)

**Step 7. See the public page.** Open the **Public award list** link (you do not need to sign in).
It lists only an award reference, the programme and the amount. No names or contact details.

![Public award list](images/21-public-awards.png)

**Step 8. Appeal a rejection.** Log out. Sign in as the applicant whose application was not funded
(the award plan in Step 4 shows which application was not funded, by the first 8 characters of its ID,
and the same 8 characters appear in that applicant's own list; applicants 01 to 05 are the eligible ones). Open the application. You see *Not approved*
and the reason. Write your reason in **Appeal this decision** and click **Open appeal**.

![Applicant view of a rejected application with the appeal box](images/23-applicant-appeal.png)

**Step 9. Decide the appeal.** Sign in as the committee again. Under **5. Appeals** click
**Uphold appeal (approve)** or **Deny appeal**, after typing a reason. If the budget has no room left,
the screen explains why an upheld appeal is not possible.

![Appeals section on the committee page](images/24-committee-appeals.png)

**Step 10. Try the applicant and reviewer sides yourself.**

1. Sign in as `applicant09@sample.test` and submit an application (Section 5.1).
2. Sign in as the committee. Under **2. Applications** click **Run eligibility check**, then, once it
   shows `eligible`, click **Assign reviewers**.
3. Sign in as one of the reviewers (the committee page lists the assigned reviewers; if you open
   `reviewer1@sample.test` and see "Nothing is assigned to you right now", try another reviewer).
   Open the application, enter scores, click **Sign and submit scores** (Section 5.2).
4. Back as the committee, the application appears in **3. Score comparison** once both reviewers have
   scored. Generate and approve a new plan.

---

## 5. Guides by role

### 5.1 Applicant

Your page is **My applications**.

**To apply**

1. Under **Apply for a scholarship**, choose the **Scholarship**. Only open scholarships are listed.
2. Enter the **Requested amount** (numbers only, for example `25000` or `25000.50`).
3. Fill in the details:

   | Field | Notes |
   |---|---|
   | Full name, Contact email, Phone, National ID | Hidden from reviewers |
   | Institution | Hidden from reviewers if the committee chose to hide it |
   | Programme, District | What you study and where you live |
   | GPA | Checked against the GPA rule |
   | Annual family income | Checked against the income rule |
   | Date of application | Optional |

4. Under **Documents you can provide**, tick the documents you have, such as Transcript. This is
   **a declaration only**. You cannot upload files from the web pages yet. If a scholarship requires a
   transcript and you do not tick it, the eligibility check will fail.
5. Write your **Personal statement** (Bangla or English).
6. Click **Submit application**.

![The application form](images/09-applicant-apply-form.png)

**To follow your application**

The list at the top shows each application's **Status**, the amount requested, and an **Open** button.
Opening it shows your status, the eligibility check result with reasons, the decision and its reason
once there is one, and a copy of what you submitted.

![My applications list and detail panel](images/10-applicant-detail.png)

**To appeal**

If an application is `rejected`, the detail panel shows **Appeal this decision**. You may open **one**
appeal. Write why the decision should be reviewed and click **Open appeal**. The committee then
decides it, and the result appears on the same panel.

![A rejected application with the appeal box](images/22-applicant-decision.png)

### 5.2 Reviewer

Your page is **Applications assigned to me**. You only see applications assigned to you.

1. Click **Open** next to an application.
2. You see the application with **identifying details hidden** (no name, contact details, ID or
   photo).
3. Enter a score for each criterion, within the range shown (for example *academic (0 to 10, weight
   0.4)*). Weights decide how much each criterion counts toward the total.
4. Click **Sign and submit scores**. A message shows your weighted total.

**Important:** submitting **signs** your scores and **cannot be undone**. Check them first. Once you
have submitted, the page shows "You submitted this review". When scoring is closed you see "Scoring is
closed for this application."

**Scoring guide.** Beside the score form is a **Scoring guide** panel. It lists each criterion's weight
and range and, where the committee has written them, a short description and the meaning of each score
band (for example "0 to 3: Weak academic record"). Use it to choose the band that best matches the
application. Where no bands are written, the panel shows only the name, weight and range. Bands that
begin "EXAMPLE WORDING" are placeholders the committee has not yet replaced. The guide explains the
scale only; it does not change how totals are calculated.

![Reviewer list of assigned applications](images/14-reviewer-list.png)
![Score form with ranges and weights](images/15-reviewer-score-form.png)
![A submitted review](images/16-reviewer-submitted.png)

If you have a conflict of interest with an applicant, tell an admin before assignment so it can be
declared (Section 5.4).

### 5.3 Committee

Your page has five numbered sections that follow the flow from top to bottom.

![Whole committee page](images/06-committee-overview.png)

**1. Scholarship**

- **Working on**: pick the scholarship. Its budget, status, allocation policy and ID are shown. The
  **ID** is what the public needs to look up published awards.
- **Set up a new scholarship** (click to expand):

  | Field | Meaning |
  |---|---|
  | Name | Shown to applicants |
  | Rule version | A label for this set of rules. The default says `PLACEHOLDER-NOT-APPROVED-v1` until a real committee approves the rules |
  | Budget | The total money available. Awards can never exceed it |
  | Fields hidden from reviewers | Extra fields to hide, comma separated (name, photo, phone, email, national ID and address are always hidden) |
  | Eligibility rules and allocation policy (JSON) | The checks and how money is shared. See below |
  | Scoring rubric (JSON) | The criteria reviewers score. Each criterion may also have a short `description` and score `bands` (up to 10, each with `from`, `to` and `text`) that appear as the reviewers' scoring guide (Section 5.2). Each text is limited to 200 characters |

![Set up a new scholarship form](images/07-new-scholarship.png)

**Eligibility rules.** Each rule has an `id`, a `type`, and a `message` shown when it fails. The types are:

| Type | What it checks | Example |
|---|---|---|
| `min` | A number is at least a value | GPA at least 3.5 |
| `max` | A number is at most a value | Family income at most 600000 |
| `equals` | A field equals a value | Programme is "STEM" |
| `in_set` | A field is one of several values | District is in a list |
| `required_document` | The applicant declared a document | Transcript required |
| `date_before` / `date_after` | A date falls before or after a date | Applied before the deadline |

The same JSON holds the **allocation policy**: `stop_at_first_unfit` (stop funding at the first
application that no longer fits the budget) or `skip_unfit` (skip it and keep going), and
`cap_per_award` (the most any one award can be).

**Scoring rubric.** A list of criteria, each with a range and a **weight**, plus a
`disagreement_threshold`. Weights decide how much each criterion counts. When two reviewers' totals
differ by more than the threshold, the application is flagged.

**2. Applications**

A table of every application for this scholarship, with its **Status**. Buttons depend on status:

- **View**: opens the detail panel (evidence, eligibility result, assigned reviewers, any decision,
  and the AI suggestions box).
- **Run eligibility check** (when `submitted`): applies the rules. A status line shows progress.
- **Assign reviewers** (when `eligible`): picks reviewers automatically. The system never picks a
  reviewer with a declared conflict, and gives each reviewer a limited workload.

![Applications table with action buttons](images/12-committee-applications.png)
![Eligibility check running](images/13-eligibility-running.png)

For an application in `proposed` or `appealed` status, the detail panel also offers **Approve** and
**Reject**. A **reason is required**.

**3. Score comparison**: reviewers' totals side by side with the mean, the spread, and **FLAGGED**
where reviewers disagree strongly. Disagreement is shown, never hidden.

**4. Award plan**

1. Click **Snapshot scores and generate award plan**. This freezes the current scores and proposes
   awards ranked by score, within the budget. Each row shows the rank, score, amount and outcome
   (*funded*, *capped*, *stopped*, *unfit* or *no request*), and the budget left before it.
2. Review it. When happy, click **Approve this plan**. This signs a decision for each application.
   Funded applications are approved; the others are rejected with a recorded reason.
3. Click **Publish approved awards** to make them visible on the public page.

**5. Appeals**: shows appeals opened by applicants, with what they wrote. For an open appeal, type a
reason and click **Uphold appeal (approve)** or **Deny appeal**.

### 5.4 Admin

Your page is **Administration**. Admins prepare the system. They have no say over any application.

**Users.** The table lists every user with their email, role and whether they are **Active**. To add
one: enter the email and an initial password (12+ characters), choose the role (`committee`,
`reviewer`, `admin` or `applicant`), and click **Create user**. Give the person their password
privately. Applicants can also create their own accounts on the sign-in page.

![Admin users table and create-user form](images/03-admin-users.png)

**Conflicts of interest.** If a reviewer has a relationship with an applicant, declare it **before**
the committee assigns reviewers:

1. Choose the **Reviewer**.
2. Fill in **either** the **Application ID** or the **Applicant reference**.
3. Enter a **Reason** and click **Declare conflict**.

That reviewer will never be assigned to, and can never score, that application or applicant, even if
someone tries to go around the screen.

![Conflicts form and table](images/05-admin-conflicts.png)

*Practical note:* the application list screens show only the first 8 characters of an ID, while the
form wants the full value. If you do not have the full application ID, ask whoever runs the server to
look it up, or have them declare the conflict for you.

### 5.5 Public visitor

Open the **Public award list** page, enter the **Scholarship ID** you were given, and click **Show
awards**. You see the award reference, programme and amount. Nothing personal is ever shown.

---

## 6. What the statuses mean

| Status | Meaning | What happens next |
|---|---|---|
| `submitted` | The applicant has applied | The committee runs the eligibility check |
| `ineligible` | Did not meet a rule | Final, with reasons shown |
| `eligible` | Met all rules | The committee assigns reviewers |
| `assigned` | Reviewers chosen | Reviewers score |
| `under_review` | Some reviews are in | Waiting for the rest |
| `reviewed` | All assigned reviews submitted | Included in the next award plan |
| `proposed` | In an award plan awaiting approval | The committee approves the plan |
| `approved` | Funded and signed off | Can be published |
| `rejected` | Not funded or not approved | The applicant may appeal once |
| `appealed` | An appeal is open | The committee decides |
| `rejected_final` | Appeal denied | Final |
| `published` | Visible on the public page | Done |

---

## 7. Messages you may see

| Message | What it means | What to do |
|---|---|---|
| "This record changed since you loaded it. Reload and try again" | Someone else changed it first | Reload the page and repeat your action |
| "Not possible: ..." | A rule blocks the action. The reasons are listed | Read the reasons. Common ones: a conflicted reviewer, or not enough budget |
| "You are not allowed to do that." | Your role cannot do this | Check you are signed in with the right account |
| "Invalid input: ..." | A form field is wrong | Fix the field named in the message |
| "Not found." | The item does not exist or is not yours | Check the ID and your account |
| "Cannot reach the server..." | The site cannot contact the back end | Check your connection. If it persists, tell the person who runs the server |
| Sent back to the sign-in page | Your 60-minute session ended | Sign in again |
| Eligibility check or award plan "failed: ..." | The background job failed | Try again. If it repeats, tell the person who runs the server |

![An example error message](images/26-error-message.png)

---

## 8. Rules the system enforces

These are built into the database, not just the screens, so they hold even if someone tries to
work around the page.

- A **conflicted reviewer** can never be assigned to or score that applicant.
- **Total awards never exceed the budget**, even if two committee members act at the same moment.
- **Reviewers see applications with identifying details hidden.**
- **Submitted scores and signed decisions cannot be edited.** Approved records are locked.
- **Two people cannot overwrite each other.** The second person gets the "record changed" message.
- **Rejected applications keep their reviews and appeal evidence.** Nothing is hard-deleted.
- **Published lists show only approved fields.**
- **AI suggestions never change a decision.**

---

## 9. Not in this version

- **No document upload screen yet.** The specification calls for one and the back end is ready, but
  the web pages were never finished. Applicants declare their documents instead.
- **No delete or deactivate buttons for users or applications.** Removing an account is done by the
  person who runs the server, directly in the database.
- **Conflict forms need full IDs** that the screens do not show in full (Section 5.4).
- **Rules and rubrics are placeholders.** A real committee must define the eligibility rules, fairness
  criteria, conflict policy and appeals process before real use. See `docs/LIMITATIONS.md`.
- This is a proposed blueprint implementation. It does not claim fairness, accuracy or legal validity.

---

## 10. Screenshot checklist

Save each file in `docs/images/` with exactly this name. A phone or laptop screenshot cropped to the
relevant part of the page works well.

| # | File name | What to capture | Section |
|---|---|---|---|
| 00 | `00-roles-overview.png` | Optional: a simple diagram of the five roles | 1 |
| 01 | `01-sign-in.png` | The sign-in page including the create-account form | 3 |
| 03 | `03-admin-users.png` | Admin page: users table and create-user form | 5.4 |
| 05 | `05-admin-conflicts.png` | Admin page: conflicts form and table | 5.4 |
| 06 | `06-committee-overview.png` | Committee page: scholarship info and applications table | 4, 5.3 |
| 07 | `07-new-scholarship.png` | "Set up a new scholarship" expanded, showing the JSON boxes | 5.3 |
| 09 | `09-applicant-apply-form.png` | Applicant page: the apply form | 5.1 |
| 10 | `10-applicant-detail.png` | Applicant page: application list with the detail panel open | 5.1 |
| 11 | `11-ineligible-detail.png` | Committee: an ineligible application with its reasons | 4 |
| 12 | `12-committee-applications.png` | Committee: applications table with Run eligibility / Assign buttons visible | 5.3 |
| 13 | `13-eligibility-running.png` | Committee: the status line while a check is running | 5.3 |
| 14 | `14-reviewer-list.png` | Reviewer page: list of assigned applications | 5.2 |
| 15 | `15-reviewer-score-form.png` | Reviewer: an application with the score form | 5.2 |
| 16 | `16-reviewer-submitted.png` | Reviewer: "You submitted this review" | 5.2 |
| 17 | `17-score-comparison.png` | Committee: score comparison with a FLAGGED row | 4 |
| 18 | `18-award-plan.png` | Committee: a proposed award plan | 4 |
| 19 | `19-plan-approved.png` | Committee: the "Plan approved" message | 4 |
| 20 | `20-published.png` | Committee: the publish confirmation with the public link | 4 |
| 21 | `21-public-awards.png` | Public award list page with results | 4 |
| 22 | `22-applicant-decision.png` | Applicant: a rejected application showing the decision and reason | 5.1 |
| 23 | `23-applicant-appeal.png` | Applicant: the appeal box | 4 |
| 24 | `24-committee-appeals.png` | Committee: Appeals section with an open appeal | 4 |
| 25 | `25-advisory-suggestions.png` | Committee: the "suggestions (never used for any decision)" box | 2 |
| 26 | `26-error-message.png` | Any error message, for example the "record changed" one | 7 |

The numbers are not consecutive. Only the files in this list are needed.
