"""Verify Study Planner two-page navigation (Multiple Choice Q&A + Flashcard), zero-topic flow, recovery, access, and 320px layout."""

import os
import re
import socket
import subprocess
import sys
import time

import httpx
from playwright.sync_api import sync_playwright


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def wait_for_server(url):
    for _ in range(80):
        try:
            if httpx.get(url + '/planner', timeout=0.5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.25)
    raise RuntimeError('Practice quiz fixture did not start')


def sign_in(page, url, path='/planner'):
    page.goto(url + path)
    page.get_by_role('button', name='Sign In', exact=True).click()


def check_empty_planner_and_full_journey(page, url):
    # 1. Zero topics: minimal empty state visible, NO duplicate top-level Q&A/Flashcards entry rows
    sign_in(page, url, '/planner')
    page.locator('[data-testid="planner-empty-state"]').wait_for(timeout=10000)
    assert page.locator('[data-testid="planner-entry-multiple-choice"]').count() == 0
    assert page.locator('[data-testid="planner-entry-flashcards"]').count() == 0

    # 2. Create a topic via the unified + New Topic modal
    page.locator('[data-testid="planner-new-topic-btn"]').click()
    name_input = page.locator('[data-testid="new-topic-name-input"]')
    name_input.wait_for(timeout=5000)
    name_input.fill('Computer Networks')
    page.locator('[data-testid="confirm-create-topic-btn"]').click()

    # Verify compact card shows "No study sets yet", NO "Target: No date", and state-aware "+ Q&A" / "+ Flashcards"
    card = page.locator('[data-testid^="topic-card-"]').first
    card.wait_for(timeout=8000)
    card_text = card.inner_text()
    assert 'Computer Networks' in card_text
    assert 'No study sets yet' in card_text
    assert 'Target: No date' not in card_text
    mc_btn = card.locator('[data-testid^="topic-mc-btn-"]')
    fc_btn = card.locator('[data-testid^="topic-fc-btn-"]')
    assert '+ Q&A' in mc_btn.inner_text()
    assert '+ Flashcards' in fc_btn.inner_text()

    # 3. Click "+ Q&A" on the topic card -> opens /planner/multiple-choice?topic=<id> bound to this topic
    mc_btn.click()
    page.wait_for_url(re.compile(r'/planner/multiple-choice\?topic='), timeout=8000)
    page.get_by_role('heading', name='Multiple Choice Q&A').wait_for(timeout=5000)
    page.locator('[data-testid="active-topic-pill"]').wait_for(timeout=5000)
    page.get_by_text('Question options', exact=True).click()
    page.locator('[data-testid="quiz-count-caution"]').wait_for(state='visible', timeout=5000)

    # Validate invalid counts
    count_input = page.get_by_label('Number of questions')
    assert count_input.input_value() == '10'
    for bad in ('0', '31', '2.5', ''):
        count_input.fill(bad)
        page.locator('[data-testid="quiz-count-error"]').wait_for(state='visible', timeout=3000)
        assert page.locator('[data-testid="study-primary-generate-btn"]').is_disabled()
    count_input.fill('2')
    page.locator('[data-testid="quiz-count-error"]').wait_for(state='hidden', timeout=3000)

    # Choose sparse document first -> failure keeps topic bound -> recover to valid document
    page.locator('[data-testid="study-library-select"]').click()
    page.get_by_text('Sparse Outline Notes [TXT]').click()
    page.locator('[data-testid="study-primary-generate-btn"]').click()
    page.locator('[data-testid="generation-error-panel"]').wait_for(timeout=8000)
    page.locator('[data-testid="choose-another-source-btn"]').click()

    # Now pick valid networking lesson -> topic already selected -> generate directly!
    page.get_by_text('Question options', exact=True).click()
    page.get_by_label('Number of questions').fill('2')
    page.locator('[data-testid="study-library-select"]').click()
    page.get_by_text('Networking Metrics Lesson [TXT]').click()
    page.locator('[data-testid="study-primary-generate-btn"]').click()
    page.locator('[data-testid="quiz-start-btn"]').wait_for(timeout=10000)

    # Complete one Q&A attempt using keyboard radio navigation
    page.locator('[data-testid="quiz-start-btn"]').click()
    page.locator('[data-testid="quiz-progress-heading"]').wait_for(timeout=5000)
    assert 'Question 1 of 2' in page.locator('[data-testid="quiz-progress-heading"]').inner_text()

    # Leaving mid-attempt prompts confirmation
    page.locator('[data-testid="back-to-planner-btn"]').click()
    page.get_by_text('Leave current quiz attempt?').wait_for(timeout=3000)
    page.get_by_role('button', name='Stay', exact=True).click()

    radios = page.locator('[data-testid="quiz-radiogroup"] [role="radio"]')
    assert radios.count() == 3
    radios.nth(0).focus()
    page.keyboard.press('ArrowDown')
    page.wait_for_function(
        "() => document.querySelectorAll('[data-testid=\"quiz-radiogroup\"] [role=\"radio\"]')[1].getAttribute('aria-checked') === 'true'",
        timeout=3000,
    )
    page.locator('[data-testid="quiz-check-btn"]').click()
    page.locator('[data-testid="quiz-feedback-panel"]').wait_for(timeout=5000)
    # Open in Reader link is present for library-backed quiz
    reader_href = page.locator('[data-testid="quiz-open-reader-btn"]').get_attribute('href')
    assert reader_href and reader_href.startswith('/read/book-net'), reader_href
    page.locator('[data-testid="quiz-next-btn"]').click()

    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"quiz-progress-heading\"]')?.textContent.includes('Question 2 of 2')",
        timeout=5000,
    )
    # Go back to Q1 via jumper pill, verify locked feedback, then return to Q2
    page.locator('[data-testid="quiz-jumper"]').wait_for(timeout=5000)
    page.locator('[data-testid="quiz-jump-1"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"quiz-progress-heading\"]')?.textContent.includes('Question 1 of 2')",
        timeout=5000,
    )
    page.locator('[data-testid="quiz-feedback-panel"]').wait_for(timeout=5000)
    page.locator('[data-testid="quiz-next-btn"]').click()
    page.wait_for_function(
        "() => document.querySelector('[data-testid=\"quiz-progress-heading\"]')?.textContent.includes('Question 2 of 2')",
        timeout=5000,
    )
    page.locator('[data-testid="quiz-radiogroup"] [role="radio"]').nth(0).click()
    page.locator('[data-testid="quiz-check-btn"]').click()
    page.locator('[data-testid="quiz-next-btn"]').click()
    page.locator('[data-testid="quiz-results-score"]').wait_for(timeout=5000)
    assert 'of 2 correct' in page.locator('[data-testid="quiz-results-score"]').inner_text()

    # Cross-mode handoff: Generate Flashcards from same book -> preselects book on /planner/flashcards?topic=...
    page.locator('[data-testid="quiz-results-cross-mode-btn"]').click()
    page.wait_for_url(re.compile(r'/planner/flashcards\?topic='), timeout=8000)
    page.get_by_role('heading', name='Flashcard').wait_for(timeout=5000)
    page.locator('[data-testid="study-selected-source"]').wait_for(state='visible', timeout=5000)
    page.locator('[data-testid="study-primary-generate-btn"]').click()
    page.get_by_text('Card 1 of').wait_for(timeout=10000)
    page.get_by_role('button', name='Flip Card').click()

    # Return to planner -> verify compact badges AND state-aware button transition ("Q&A" / "Flashcards" without "+")
    page.locator('[data-testid="back-to-planner-btn"]').click()
    page.wait_for_url('**/planner', timeout=8000)
    page.locator('[data-testid^="topic-quiz-badge-"]').first.wait_for(timeout=5000)
    page.locator('[data-testid^="topic-fc-badge-"]').first.wait_for(timeout=5000)
    page.locator('[data-testid^="topic-score-badge-"]').first.wait_for(timeout=5000)
    assert page.locator('[data-testid^="topic-mc-btn-"]').first.get_attribute('data-has-material') == 'true'
    assert page.locator('[data-testid^="topic-fc-btn-"]').first.get_attribute('data-has-material') == 'true'

    # Delete confirmation dialog protects saved material
    page.locator('[data-testid^="topic-delete-btn-"]').first.click()
    page.locator('[data-testid="confirm-delete-topic-btn"]').wait_for(timeout=5000)
    page.get_by_role('button', name='Cancel', exact=True).click()
    page.get_by_text('Computer Networks', exact=True).wait_for(timeout=5000)

    # 4. Access isolation: stale or other user's topic ID shows generic "Topic unavailable" and leaks nothing
    page.goto(url + '/planner/multiple-choice?topic=other-user-topic')
    page.get_by_text('Topic unavailable').wait_for(timeout=5000)
    assert 'Secret Quiz Prompt' not in page.content()
    assert 'Private Other Student Topic' not in page.content()

    page.goto(url + '/planner/flashcards?topic=nonexistent-id')
    page.get_by_text('Topic unavailable').wait_for(timeout=5000)


def check_mobile_320_layout(page, url):
    sign_in(page, url, '/planner')
    page.get_by_text('Your Study Topics').wait_for(timeout=10000)
    assert page.evaluate('document.documentElement.scrollWidth') <= 322

    # Verify compact topic card density on 320px phone (< 195px tall) and side-by-side Q&A / Flashcards actions
    card = page.locator('[data-testid^="topic-card-"]').first
    card.wait_for(timeout=8000)
    box = card.bounding_box()
    assert box and box['height'] <= 195, f'Topic card too tall on 320px phone: {box}'

    mc_btn = card.locator('[data-testid^="topic-mc-btn-"]')
    fc_btn = card.locator('[data-testid^="topic-fc-btn-"]')
    mc_box = mc_btn.bounding_box()
    fc_box = fc_btn.bounding_box()
    assert mc_box and fc_box and abs(mc_box['y'] - fc_box['y']) < 4, 'Q&A and Flashcards buttons must be side-by-side'

    # Open topic's Q&A at 320px
    mc_btn.click()
    page.wait_for_url(re.compile(r'/planner/multiple-choice\?topic='), timeout=10000)
    page.get_by_role('heading', name='Multiple Choice Q&A').wait_for(timeout=8000)
    assert page.evaluate('document.documentElement.scrollWidth') <= 322

    # Return to planner and open Flashcards at 320px
    page.locator('[data-testid="back-to-planner-btn"]').click()
    page.wait_for_url('**/planner', timeout=10000)
    page.get_by_text('Your Study Topics').wait_for(timeout=8000)
    page.locator('[data-testid^="topic-fc-btn-"]').first.click()
    page.wait_for_url(re.compile(r'/planner/flashcards\?topic='), timeout=10000)
    page.get_by_role('heading', name='Flashcard').wait_for(timeout=8000)
    assert page.evaluate('document.documentElement.scrollWidth') <= 322


def main():
    port = free_port()
    url = f'http://127.0.0.1:{port}'
    server = subprocess.Popen(
        [sys.executable, '-m', 'browser_checks.practice_quiz_fixture', str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(url)
        with sync_playwright() as playwright:
            launch = {'headless': True}
            if os.environ.get('LIBRE_BROWSER_CHANNEL'):
                launch['channel'] = os.environ['LIBRE_BROWSER_CHANNEL']
            browser = playwright.chromium.launch(**launch)
            try:
                desktop_ctx = browser.new_context(viewport={'width': 1280, 'height': 900})
                desktop = desktop_ctx.new_page()
                check_empty_planner_and_full_journey(desktop, url)
                desktop_ctx.close()

                mobile_ctx = browser.new_context(viewport={'width': 320, 'height': 640})
                mobile = mobile_ctx.new_page()
                check_mobile_320_layout(mobile, url)
                mobile_ctx.close()
            finally:
                browser.close()
    finally:
        server.terminate()
        try:
            server.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.communicate()


if __name__ == '__main__':
    main()
