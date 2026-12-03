import asyncio, os, re
from playwright.async_api import async_playwright
B = "http://127.0.0.1:5055"
results = []
def ok(cond, label):
    results.append((bool(cond), label))
    print(("PASS " if cond else "FAIL ") + label)

async def main():
    async with async_playwright() as p:
        chrome = "/usr/bin/google-chrome"  # use installed Chrome if present, else Playwright's own Chromium
        br = await p.chromium.launch(executable_path=chrome if os.path.exists(chrome) else None, args=["--no-sandbox"])
        ctx = await br.new_context(viewport={"width": 1200, "height": 900}, bypass_csp=True)
        pg = await ctx.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and errors.append(m.text))
        pg.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        txt = lambda sel: pg.text_content(sel)

        # Home
        await pg.goto(B + "/"); await asyncio.sleep(3.0)
        ok("Buzz first, think second." in await txt("h1"), "home headline")
        ok("Certamen" in await txt("#demo-result"), "home demo plays and shows Certamen")
        ok(await pg.is_visible("text=Play this week's round"), "home button says round")

        # Register (email can't send in the test server -> friendly error, nothing half-created)
        await pg.goto(B + "/register_page")
        await pg.fill("#register-username", "class_act"); await pg.fill("#register-email", "x@example.com")
        await pg.fill("#register-password", "abc"); await pg.select_option("#register-level", "Novice")
        await pg.click("#registerBtn"); await asyncio.sleep(0.3)
        ok("at least 6" in (await txt("#register-error")), "register: short password caught")
        await pg.fill("#register-password", "secret12"); await pg.click("#registerBtn")
        await pg.wait_for_function("document.getElementById('register-error').textContent.length > 0 && !document.getElementById('registerBtn').disabled", timeout=30000)
        ok(await txt("#register-error") != "", "register: server answered (" + (await txt("#register-error"))[:50] + ")")

        # Login errors + forgot password
        await pg.goto(B + "/login")
        await pg.fill("#login-username", "tester"); await pg.fill("#login-password", "wrong"); await pg.click("#loginBtn")
        await pg.wait_for_function("document.getElementById('login-error').textContent.length > 0")
        ok("don't match" in await txt("#login-error"), "login: wrong password message")
        await pg.click("#forgotLink"); await pg.fill("#reset-email", "nobody@example.com"); await pg.click("#sendResetLink")
        await pg.wait_for_function("document.getElementById('reset-message').textContent.length > 0")
        ok("on its way" in await txt("#reset-message"), "forgot password: generic reply")
        await pg.click("#backToLogin")

        # Login
        await pg.fill("#login-username", "tester"); await pg.fill("#login-password", "secret1"); await pg.click("#loginBtn")
        await pg.wait_for_url("**/game"); await pg.wait_for_selector("#difficulty-screen:not(.hidden)"); await asyncio.sleep(0.4)
        ok("Welcome back, tester!" in await txt("#greeting"), "level picker greets by name")
        ok(await pg.is_visible("text=Log out") and await pg.is_visible("text=Add questions"), "nav shows Log out and admin link")
        ok(await pg.is_disabled("[data-level=advanced] .round-full") and "Not out yet" in await txt("[data-level=advanced] .round-full"), "level without questions disabled with reason")

        async def answer_current(correct=True, wait_out=False):
            await pg.wait_for_selector("#buzzButton:not(.hidden)")
            if wait_out:
                await pg.wait_for_selector("#nextButton:not(.hidden)", timeout=30000)
                return "timeout"
            await asyncio.sleep(1.5)
            q = (await txt("#question")) or ""
            await pg.keyboard.press("Space")
            await pg.wait_for_selector("#answer-row:not(.hidden)")
            mapping = {"france": "paris", "planet": "terra", "two plus": "4", "ocean": "pacific", "prime": "2", "three times": "9"}
            guess = "wrong answer"
            if correct:
                for k, v in mapping.items():
                    if k in q.lower():
                        guess = v
            await pg.fill("#answerInput", guess); await pg.press("#answerInput", "Enter")
            await pg.wait_for_selector("#nextButton:not(.hidden)")
            return await txt("#result")

        # Novice: start, answer, refresh mid-game, resume, finish
        await pg.click("[data-level=novice] .round-full"); await pg.wait_for_selector("#startButton:not(.hidden)")
        ok("Start question 1" in await txt("#startButton"), "game waits for Start")
        await pg.click("#startButton")
        r1 = await answer_current(True)
        ok("Correct" in r1, "question 1 answered correctly: " + r1[:40])
        await pg.click("#nextButton"); await pg.wait_for_selector("#buzzButton:not(.hidden)")
        await pg.reload(); await pg.wait_for_selector("#difficulty-screen:not(.hidden)"); await asyncio.sleep(0.4)
        await pg.click("[data-level=novice] .round-full"); await pg.wait_for_selector("#startButton:not(.hidden)")
        ok("Picking up where you left off" in await txt("#result"), "refresh resumes the game")
        ok("Start tiebreaker 1" in await txt("#startButton"), "resume skips the forfeited question")
        await pg.click("#startButton")
        r3 = await answer_current(True)
        ok("Correct" in r3, "tiebreaker answered correctly: " + r3[:40])
        ok("Answer:" in r3 and "{" not in r3, "answer shown in plain words")
        ok("See my results" in await txt("#nextButton"), "last question offers results")
        await pg.click("#nextButton"); await pg.wait_for_selector("#summary:not(.hidden)")
        ok("Nice playing!" in await txt("#summary"), "results screen")
        rows = await pg.eval_on_selector_all(".summary-list li", "ls => ls.length")
        ok(rows == 3, "results list all 3 questions")

        # Choose another level without reload; novice now played
        await pg.click("text=Choose another round"); await pg.wait_for_selector("#difficulty-screen:not(.hidden)"); await asyncio.sleep(0.4)
        ok("Played" in await txt("[data-level=novice] .round-full"), "played level marked")
        # Intermediate: no tiebreakers, let one time out
        await pg.click("[data-level=intermediate] .round-full"); await pg.wait_for_selector("#startButton:not(.hidden)")
        await pg.click("#startButton")
        await answer_current(wait_out=True)
        ok("Time's up" in await txt("#result"), "buzz timer runs out -> Time's up")
        ok("See my results" not in await txt("#nextButton"), "more questions remain")
        await pg.click("#nextButton")
        r5 = await answer_current(True)
        ok("Correct" in r5, "intermediate answered correctly: " + r5[:40])
        ok("See my results" not in await txt("#nextButton"), "tiebreaker still to come")
        await pg.click("#nextButton")
        r6 = await answer_current(True)
        ok("Correct" in r6, "intermediate tiebreaker answered: " + r6[:40])
        ok("See my results" in await txt("#nextButton"), "after the tiebreaker -> results")
        await pg.click("#nextButton"); await pg.wait_for_selector("#summary:not(.hidden)")
        ok(True, "intermediate finished")

        # Leaderboard
        await pg.goto(B + "/leaderboard_page"); await pg.wait_for_selector(".board li")
        me = await pg.eval_on_selector_all(".board li.me", "ls => ls.map(l => l.textContent)")
        ok(len(me) == 2, "my rows highlighted on 2 boards: " + str(me))

        # Admin: add, view, delete
        await pg.click("text=Add questions"); await pg.wait_for_selector("#weeks-table tbody tr")
        await pg.fill("#paste-box", "Quae lingua? \t Latina \t advanced \t main\nTie? \t 4 \t advanced \t tb")
        await pg.click("#check-btn"); await pg.wait_for_function("document.getElementById('message').textContent.includes('look good')")
        await pg.click("#save-btn"); await pg.wait_for_function("document.getElementById('message').textContent.includes('Saved')")
        ok("Saved 2" in await txt("#message"), "admin saves pasted questions")
        week_val = await pg.evaluate("document.querySelector('#weeks-table tbody tr').textContent")
        await pg.click("#weeks-table button:has-text('View') >> nth=0"); await pg.wait_for_selector("#viewer:not(.hidden)")
        ok("," in await txt("#viewer-title"), "admin viewer title")
        await pg.click("#weeks-table button:has-text('Delete') >> nth=0")
        await pg.wait_for_function("document.getElementById('message').textContent.includes('Deleted')")
        ok(True, "admin delete")

        # Logout via the top bar
        await pg.click("text=Log out"); await pg.wait_for_url(B + "/")
        ok(await pg.is_visible("text=Log in"), "logout returns home signed out")
        await pg.goto(B + "/game"); ok("/login" in pg.url, "game requires login after logout")

        real_errors = [e for e in errors if "favicon" not in e]
        ok(not real_errors, "no JavaScript errors: " + str(real_errors[:3]))
        await br.close()
    failed = [l for c, l in results if not c]
    print(f"{len(results) - len(failed)}/{len(results)} passed", "FAILED:" if failed else "", failed)

asyncio.run(main())
