# Web chat page: manual browser checklist

**This is a human runbook step.** Run it once, at the first deploy of the web chat page (M1.5), against the deployed gateway. It covers what automated tests cannot: real browsers, keyboard use, screen readers, real network timing and a real certificate. Like the first-wake speed checks (SM-8, NFR-16) it is not run by any agent, and it does not block Release-ready. Record the result (pass, fail, notes) next to each item. The deploy side is in [deploy/RUNBOOK.md](../deploy/RUNBOOK.md); the automated tests for the same behavior are listed in [traceability.md](traceability.md).

Prepare: the deployed gateway address `https://<gateway-ip>/chat`, one invited (P1) key and one admin (P0) key (use a throwaway admin key and revoke it afterwards), and a clean browser profile or private window. Never paste a real key into notes, screenshots or tickets.

## 1. Address and certificate (A-11, FR-35)

- [ ] `https://<gateway-ip>/chat` opens in current Chrome, Firefox and Safari with no certificate warning (the IP-address certificate is accepted for a page).
- [ ] `http://<gateway-ip>/chat` does not work (no redirect is expected; this is stated in the docs).
- [ ] `https://<gateway-ip>/chat/` (trailing slash) and `https://<gateway-ip>/` show the plain JSON `not_found` error, not a page.

If the certificate is not accepted, stop and raise a PRD change request (PRD A-11).

## 2. Key entry (FR-36)

- [ ] The key field is masked. The address shown beside it matches the address in the browser bar.
- [ ] A wrong key shows "Your key was not accepted. Enter it again." and asks again.
- [ ] A correct key clears the field and shows the model name, the tier and the data notice.
- [ ] Password manager: the browser offers to save and fill the key; fill works (this is allowed by design).
- [ ] Reload the page: the key is gone and must be entered again. Open the browser's storage inspector (local storage, session storage, cookies, IndexedDB): nothing was stored by the page. The key is not in the URL, the tab title or the console.
- [ ] Forget key clears the key and the conversation. After a page-restore by the Back button the key is asked for again.

## 3. Chat flow (FR-38 to FR-43, FR-47 to FR-49)

- [ ] Send with the button; on desktop Enter sends and Shift+Enter adds a line; on a phone or tablet only the button sends.
- [ ] The answer streams in progressively and the input stays responsive.
- [ ] Stop while text is arriving keeps the partial text, marked stopped; Send works again.
- [ ] Stop while waiting (send two requests quickly with an invited key, or use a cold start) cancels the wait.
- [ ] Copy puts the raw answer text on the clipboard. Regenerate replaces the last answer.
- [ ] New chat clears the thread. With a non-empty thread, reload or close shows the leave-page confirmation (iOS Safari: best effort; note what happens).
- [ ] Cold start: with the GPU asleep, a message shows the waiting status with elapsed seconds, the "up to about 5 minutes" text and the starting countdown, then the answer arrives (automatic retry). Note the time from Send to first text.
- [ ] Too long: paste a very long text (above the input limit) and check the "conversation is too long" message with New chat and "Continue with recent turns only"; the latter leaves out old turns, shows a note and resends.
- [ ] A refused request (for example send many messages quickly to hit the rate limit) shows a plain-language message with when to retry, and your message stays in the box.

## 4. Data notice (FR-46, R-S-1, R-S-2)

- [ ] Invited key: the notice says messages and answers are not stored by the service, prompts are processed by a third-party GPU provider, and the conversation is lost on reload.
- [ ] Admin key: the notice says messages and answers are stored by the service, that answers the service finished are stored for the number of days the operator configured (compare with the P0 `content_days` in the retention settings) even if the connection dropped, that an automatic retry may store a second copy, that prompts are processed by a third-party GPU provider, and that the conversation is lost on reload.

## 5. Rendering (FR-44, FR-53)

- [ ] Ask the model for a list, bold, italic, inline code, a code block and a link. They render; raw HTML typed in a message or answer (for example `<b>x</b>`) is shown as text.
- [ ] A link shows its host in brackets, opens only on click, in a new tab. Hovering or loading the page never contacts the link target.
- [ ] Hebrew text and mixed Hebrew/English text read in the right direction in both your message and the answer and in the input box; code blocks stay left to right.

## 6. Browsers and layout (NFR-18)

Run sections 2 and 3 in each of: Chrome, Firefox and Safari on desktop; Safari on iOS; Chrome on Android.

- [ ] All of the above works in each.
- [ ] At 360 px width (browser responsive mode or a small phone) the page is usable with no horizontal scrolling.

## 7. Accessibility (NFR-19)

- [ ] Every control can be reached and used with the keyboard alone (Tab, Shift+Tab, Enter, Space) and shows a visible focus outline.
- [ ] With a screen reader (VoiceOver on macOS or iOS), the key field and controls have labels, and waiting, starting, done, stopped and error states are announced. Streamed text is not read out token by token.

## 8. Network and timing (SM-9, NFR-16, SM-8)

- [ ] Open the browser's network panel, load the page and run a chat. Every request goes to the gateway address only: no CDN, font, analytics or other origin (SM-9).
- [ ] The response headers of `/chat` include a Content-Security-Policy, and there is no `Set-Cookie`. The browser console shows no CSP violations.
- [ ] Page load: with an empty cache over a normal home connection, the page is ready for key entry within 3 s (NFR-16). Record the number.
- [ ] SM-8: someone who has only the onboarding guide and a key opens the page and gets a streamed answer from a warm service within 3 minutes. Record the time.
- [ ] The total transferred for the first visit is about 100 KB or less uncompressed.

## After the run

Write the date, browsers and versions, and any failures in your own notes. A failure in sections 1, 2 or 8 should be raised as a bug or PRD change request; the others are noted for the next change. Revoke the throwaway admin key (`lls keys revoke <name>`).
