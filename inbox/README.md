# Local HTML inbox

Save profile .html/.htm files directly here. Keep optional *_files resources beside the HTML. Do not put files in archive/ for processing. This directory's contents are ignored except this README.

Use `python3 contacts.py profile inbox/person.html --export-review reports/NEW --summary` and delegate the returned task file for independent review. Successful reviewed imports move related files into archive/<sha256>/. No scripts or network resources are executed.

Company/careers HTML can be explicitly attached with --company-html. It remains reusable and is not archived with a person. Keep generated packages and logs in reports/.
