# Security Policy

## Supported Versions
We actively maintain the latest branch of this repository.  
Security updates will be applied to:
- **Main branch** (default)
- Any tagged release marked as stable

Older or experimental branches may not receive security patches.

## Reporting a Vulnerability
If you discover a security issue in this project, please follow **responsible disclosure**:

1. **Do not open a public issue** describing the vulnerability.
2. Instead, email the maintainer directly at: **subhra@linuxmail.org**
3. Include:
   - A clear description of the vulnerability
   - Steps to reproduce
   - Potential impact
   - Suggested fix (if possible)

We aim to acknowledge reports within **7 days** and provide a resolution or mitigation plan within **30 days**.

## Scope
This policy applies to:
- Source code in this repository
- Configuration files and scripts included here
- Any Docker, API, or deployment artifacts published under this project

It does **not** cover:
- Third-party dependencies (though we encourage reporting upstream issues)
- External services or hosting platforms

## Responsible Disclosure
We request that you:
- Give us reasonable time to investigate and fix before public disclosure
- Avoid exploiting the vulnerability beyond proof-of-concept
- Communicate privately until a patch or advisory is released

## Security Best Practices
For contributors and users:
- Keep dependencies updated
- Avoid committing secrets (API keys, passwords)
- Use HTTPS and secure channels for communication
- Follow principle of least privilege in deployment

## Acknowledgements
We appreciate the community’s help in keeping this project secure.  
Contributors who responsibly disclose vulnerabilities may be credited in release notes.