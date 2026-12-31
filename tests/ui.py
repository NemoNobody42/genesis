from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={"width": 1360, "height": 890})
    p.set_default_timeout(5000)
    p.on("pageerror", lambda err: print("PAGE ERROR", err))
    p.goto("http://127.0.0.1:18787")
    p.locator("#login input[type=password]").fill(Path(".password").read_text().strip())

    def click(text):
        p.get_by_role("button", name=text, exact=True).first.click()

    click("Sign in")
    p.wait_for_selector("#profile-form,#headline")
    if p.locator("#profile-form").count():
        p.fill("#profile-form [name=name]", "Test owner")
        click("Save profile")
    p.locator("#headline").wait_for()
    p.screenshot(path=".work/overview.png")
    if not p.locator("aside [data-act^='bot:']").count():
        click("Deploy agent")
        p.locator("#template").select_option("assistant")
        p.locator("#config button.primary").click()
        click("Approve instructions")
    else:
        p.locator("aside [data-act^='bot:']").first.click()
    click("Tools")
    p.wait_for_selector("#agent-links")
    click("Memory")
    for k, v in zip(["Subject", "Relationship", "Object"], ["Kitchen", "has", "Lamp"]):
        p.get_by_placeholder(k).fill(v)
    click("Add fact")
    p.get_by_text("Kitchen → has → Lamp").wait_for()
    click("Protocols")
    click("Chat")
    p.locator("#chat textarea").fill("Hello")
    click("Send")
    p.wait_for_timeout(4200)
    print(p.locator("#feed").inner_text()[-230:])
    click("Settings")
    click("Switch theme")
    click("Communications")
    p.wait_for_selector("#communication-map canvas")
    p.set_viewport_size({"width": 390, "height": 844})
    p.screenshot(path=".work/mobile.png")
    click("Menu")
    click("Sign out")
    p.get_by_text("Welcome back").wait_for()
    b.close()
