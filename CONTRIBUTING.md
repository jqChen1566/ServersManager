# Contributing to Server Monitor Dashboard

Thank you for your interest in contributing! Here are some guidelines to help you get started.

## Reporting Issues

- Search existing issues before opening a new one
- Include your Python version, OS, and relevant error logs
- For connection issues, describe your network topology and SSH configuration

## Pull Requests

1. Fork the repository and create a feature branch
2. Keep changes focused — one feature or fix per PR
3. Follow the existing code style (the project uses plain Python with minimal abstractions)
4. Test your changes with a real or simulated multi-server setup
5. Update documentation if you change user-facing behavior

## Development Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp config.example.json config.json
# Edit config.json for your test environment
python app.py
```

## Code Style

- Python: Follow PEP 8 conventions
- JavaScript: ES5-compatible (the dashboard uses vanilla JS without transpilation)
- HTML/CSS: Keep it simple — the dashboard is a single-page app with inline styles

## Project Structure

```
.
├── app.py              # Flask application and API routes
├── collector.py        # SSH collection and parsing logic
├── config.example.json # Example configuration (do not commit real config.json)
├── requirements.txt    # Python dependencies
├── server-monitor.service  # systemd unit file
├── scan_network.sh     # Network scanning helper
├── scan_ssh.sh         # Fast SSH port scanner
├── static/             # Static assets
├── templates/          # Jinja2 HTML templates
│   ├── dashboard.html  # Main dashboard page
│   └── top.html        # Per-server real-time top view
└── docs/               # Documentation
    ├── README_CN.md    # Chinese tutorial
    └── README_EN.md    # English tutorial
```

## Adding Support for New Job Types

The task detection logic in `collector.py` (`list_tasks` function) uses `ps` pattern matching. To add support for a new computational chemistry package, modify the `grep` patterns in the SSH command.

## Questions?

Open a discussion or issue on GitHub.
