# Build goal: develop in SDM, validate in FDHS only when needed

Recorded December 13, 2026 (Eastern).

Default to local checkouts, SDM-owned DEV sheets/scripts, and GitHub branches for development, mock runs, debugging, and repeatable tests. Use fictional or otherwise approved masked fixtures. Keep code and reusable test fixtures in the repository, not in the school's installed script as the only copy.

When a school account or real school evidence is necessary, use a narrowly scoped FDHS-owned test copy or the authorized school test surface. Verify the signed-in principal, destination, source/roster pointers and access. Start with provider sends, publishing, and triggers off unless the particular test explicitly needs them and is authorized. Do not broaden school sharing to work around a stale pointer. Keep raw student records, credentials and logs containing private data out of GitHub and personal DEV; bring back only the code, safe aggregate receipts, and approved masked fixtures.

Return to SDM/local for follow-up changes. Port reviewed versions to the intended destination when authorized. Verify the installed version and behavior there; production writes and posting approvals remain separate. If a fix originates on a school copy, backport it rather than maintaining two divergent versions.

Applies across Dottie projects and repositories. For tools with no FDHS dependency (for example, personal budget), there is no reason to use FDHS at all. This is a build goal, not a reason to redesign working tools or to bypass the account and permissions required by a service.

## In this repository

Develop transport and write behavior with local mocks. School credentials are for narrow real readback or an explicitly authorized exact write, not general development.
