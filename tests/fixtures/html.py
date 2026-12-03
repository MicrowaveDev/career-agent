"""Synthetic HTML shared by tests."""

PROFILE_URL = "https://www.linkedin.com/in/alice/"
PROFILE_HTML = """<!doctype html><html><head><meta charset="utf-8"><link rel="canonical" href="URL">
<meta property="og:url" content="URL"><script>throw new Error('do not run');</script>
<link rel="stylesheet" href="https://invalid.example/style.css"></head><body><main>
<section><h1>Alice Example</h1><p>Senior Full Stack Engineer</p><p>Example City</p><button>Message</button></section>
<section><div id="about"></div><h2><span aria-hidden="true">About</span><span class="visually-hidden">About</span></h2><p>Vue &amp; Node.js applications.</p></section>
<section><div id="experience"></div><h2>Experience</h2><p>Engineer at Example - Present</p><p>Built APIs.</p></section>
<section><h2>Education</h2><p>Example University</p></section>
<aside><h3>Recommendations</h3><a href="https://www.linkedin.com/in/other/">Another person</a></aside>
<div hidden><p>Hidden untrusted filler</p></div></main></body></html>""".replace("URL", PROFILE_URL)
COMPANY_HTML = """<html><head><link rel="canonical" href="https://acme.example/careers"><title>Acme careers</title><script>doNotExecute()</script></head><body><main><h1>Acme careers</h1><article><h2>Senior Node.js Engineer</h2><p>We are hiring a Senior Node.js Engineer for our API platform.</p><a href="/jobs/123">Senior Node.js Engineer</a></article><p>We develop AI-powered business applications.</p></main></body></html>"""
