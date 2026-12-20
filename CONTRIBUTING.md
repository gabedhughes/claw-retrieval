# Contributing

The project is developed in small, reviewable increments. The maintainer signs off on each functional module and runs live end-to-end acceptance tests. AI-assisted contributions are welcome under the boundaries in [AGENTS.md](AGENTS.md); the contributor remains responsible for the result.

## Development environment

Target Ubuntu on WSL2 for development and Ubuntu Linux for eventual server deployment. Use the Linux filesystem (for example, `~/projects/claw-retrieval`) rather than a Windows-mounted directory for the repository and container data. Docker Engine, Compose and NVIDIA Container Toolkit should already be working. Prefer Python virtual environments managed with uv, TypeScript dependencies managed with pnpm when the plugin is introduced, and Cargo if a Rust experiment is approved.

Initial preflight checks (run yourself in Ubuntu):
```bash
git --version
docker version
docker compose version
nvidia-smi
docker run --rm --gpus all ubuntu:24.04 nvidia-smi
```
The last command may pull an image. Record the installed versions in your local notes. Do not install a Linux NVIDIA display driver in WSL to resolve GPU issues.

The repository has no application dependencies or test commands yet. A later implementation PR must document the exact setup and test command for its module.

## Issue-to-PR workflow

1. Identify one roadmap milestone or specific defect. Write a small issue describing scope, interfaces, expected behavior, non-goals, and acceptance tests.
2. Branch from an up-to-date main branch, e.g. `feat/embedding-provider`, `fix/index-timeout`, or `docs/project-foundation`.
3. Develop one module; use mocks or controlled fixtures for unit tests. Review generated code and dependencies before executing it.
4. Personally validate real dependencies, failure behavior and resource usage as appropriate. Use synthetic or permitted public data.
5. Review the diff, test outputs and security implications; update documentation and ADRs if needed.
6. Commit locally, push the feature branch and open a PR against main. The maintainer decides whether to merge.

Use descriptive commits such as `docs: establish project foundation` or `feat: add embedding provider interface`. Avoid unrelated changes and do not commit private or proprietary data.

## Engineering review

- Is the scope consistent with the active milestone?
- Are inputs, outputs, failure semantics, timeouts and dependencies documented?
- Do unit tests cover normal use and failure modes?
- Are integration tests independently run and recorded (where relevant)?
- Is source provenance preserved and sensitive access controlled?
- Can another developer reproduce the results?
- Are the security and operational consequences acceptable?

Performance claims require measured data with hardware, software versions, corpus, model digest, workload and methodology recorded. Observations and hypotheses should be clearly separated.

## First documentation-only PR

Use a GitHub repository with an existing main branch. If it is completely empty and you are initializing it locally, create a main branch with an empty initial commit and push that branch yourself before creating the feature branch. If main already exists, do not reinitialize or replace it.

For a new repository:
```bash
mkdir -p ~/projects/claw-retrieval
cd ~/projects/claw-retrieval
git init -b main
git commit --allow-empty -m "chore: initialize repository"
git remote add origin git@github.com:YOUR_USERNAME/claw-retrieval.git
git push -u origin main
git switch -c docs/project-foundation
```

These are example commands, not operations performed by the project. Configure your Git identity and remote authentication first. Replace the placeholder URL; do not add a second origin if one exists.

Extract the foundation archive **into the repository root**, including dotfiles. Inspect the files and decide whether to approve the proposed ADRs and licensing. If accepting Apache-2.0, obtain the official full license text and add LICENSE; otherwise leave licensing pending.

```bash
git status --short
git add README.md AGENTS.md CONTRIBUTING.md .gitignore .editorconfig .env.example .vscode .github docs
git diff --cached --check
git diff --cached
# If you separately approved and added LICENSE:
# git add LICENSE
git commit -m "docs: establish project foundation"
git push -u origin docs/project-foundation
```

Open a PR titled **Establish project foundation and architectural standards**. Review it before merging. There is no application code, running infrastructure or CI in this PR. If using a private draft while licensing is pending, do not advertise the project as license-granted open source.
