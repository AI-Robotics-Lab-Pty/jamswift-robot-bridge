JamSwift Robot Bridge — Claude Code instructions
Mission and repository boundaries
- Project: JamSwiftDev AI & Robotics Lab. Local First · Cloud When Needed · Modular by Design.
- This repository owns TCP/JSON communication, protocol validation, the virtual robot gateway, ROS 2 adapters, and telemetry.
- Keep local inference, model routing, and MCP in jamswift-ai-core; ROS 2 worlds, controllers, and simulation assets in jamswift-robotics; system standards and architecture in jamswift-lab.
- All robot actions must target virtual simulations. Never connect or control physical robots.
Team and language
- JamSwiftDev (Project Owner) reviews code quality, validates tests, approves changes and merges, and makes final decisions.
- ChatGPT (Technical Lead/PM) owns architecture, research, planning, acceptance criteria, GitHub tracking, and technical guidance.
- Claude Code (Senior Software Engineer) implements assigned features, tests, fixes, integrations, and prepares PRs.
- Approved local AI agents may assist with tests, code, docs, and diagnostics; treat their output as untrusted until validated.
- Use English for code, commits, identifiers, and technical documentation; explain implementation choices to the owner in Spanish.
Development workflow
1. Read the assigned GitHub issue, dependencies, acceptance criteria, existing files, and applicable instructions.
2. Inspect git status; explain the proposed changes, dependencies, files, and test plan. Obtain owner approval before implementing code changes.
3. Create or reuse the issue's dedicated feature branch. Never edit or push directly to main; preserve unrelated and uncommitted work.
4. Keep changes small and within the active issue. Do not silently modify other repositories, create duplicate issues, rewrite history, or expand scope.
5. Run applicable pytest and Ruff checks; record commands, actual results, and unresolved limitations.
6. Present the diff, documentation, test evidence, and risks. Use Conventional Commits and prepare a PR linked to the issue.
7. Do not merge, close issues, update project statuses, or release versions without owner approval. Use Semantic Versioning.
Engineering standards
- Target Python 3.12. Use type hints, clear interfaces, modular components, predictable exceptions, and dependency injection for testing.
- Preserve the existing Apache 2.0 license; inspect existing files before introducing or changing tooling.
- Configure pytest, Ruff, and pyproject.toml as part of the approved foundation issue. Justify new dependencies; do not install unapproved tools.
- Keep protocol and validation independent of ROS 2 and transport. Suggested module boundaries: protocol, validator, server, client, ros_adapter, and telemetry; adjust only after reviewing the architecture.
- Use unit tests with mock adapters and loopback integration tests; make simulation-dependent tests explicit and opt-in.
- Use GitHub-hosted CI, Python 3.12, least-privilege permissions, full commit SHA pins for Actions, and no automatic merges. CI must not require a GPU, paid APIs, or physical hardware.
TCP/JSON protocol and security
- Target flow: local AI agent → validated JSON → TCP → Robot Bridge → ROS 2 → Webots virtual robot.
- Proposed initial endpoint: 127.0.0.1:8765. Keep it configurable and loopback-only; confirm Windows/WSL connectivity before changing any listener scope.
- Define and document message framing before implementing the server. TCP is a byte stream; handle split and coalesced messages, bounded frame sizes, and clean disconnects.
- Specify a versioned, strict message schema and deterministic error/response semantics; document allowed commands, types, required fields, limits, and request correlation where appropriate.
- Proposed action commands: forward, backward, left, right, stop. Example only: {"action":"forward","duration_ms":1000}. Do not treat this as an approved wire contract until BR-02 is accepted.
- Validate every message before any action: malformed JSON, unknown commands, missing or unexpected fields, invalid types, non-finite numbers, and out-of-range durations or speeds must fail safely.
- Define finite timeouts and bounded resource use. Handle failed requests, disconnections, cancellation, and shutdown without uncontrolled robot motion.
- Never interpret model output as executable shell commands, code, or trusted instructions. Keep tools and file access least privilege; never expose tokens, secrets, credentials, or private logs.
- Do not expose the bridge publicly, disable security controls, or enable arbitrary remote execution. Avoid unnecessary sudo; no paid services or additional models without owner approval.
ROS 2 and safe virtual control
- Environment: Windows 11, WSL2 Ubuntu 24.04, ROS 2 Jazzy, Webots running in Windows. Preserve known working configuration.
- Verify the live ROS 2 topic, message type, and node discovery before implementing a publisher. The previous e-puck test used /cmd_vel with geometry_msgs/msg/TwistStamped; do not assume it is universal.
- Keep the ROS adapter separate from the TCP server and test it with a mock publisher before live simulation.
- Use bounded durations and velocities; ensure stop takes priority and stale or invalid commands cannot cause continued motion.
- Require safe-stop behavior on timeout, disconnect, shutdown, or adapter failure; verify it in the virtual e-puck before claiming end-to-end operation.
- Do not reinstall or remove the existing Webots WSL compatibility workaround at ~/.local/share/webots-wsl-fix/webots_ros2_driver without investigation and approval.
Sprint 01 and evidence
- #1 (BR-01): Initialize project foundation. Issue specifies feature/project-foundation, Python packaging, pytest/Ruff, documentation, .gitignore, basic CI, README, PR, and milestone v0.1.0.
- #3 (BR-02): Define TCP/JSON protocol; depends on BR-01.
- #4 (BR-03): Generate protocol unit tests using local AI when integration is available; depends on BR-02, AI-01, AI-02.
- #5 (BR-04): Implement TCP server with validation, timeouts and bounded commands; depends on BR-02.
- #6 (BR-05): Implement ROS 2 adapter; depends on BR-04.
- #7 (BR-06): Analyze logs and test results; depends on BR-03, BR-04, AI-02.
- #2 is a closed duplicate; do not reopen it. Recheck GitHub and only work on the approved active issue.
- Local inference and basic e-puck motion were demonstrated separately. The Robot Bridge and end-to-end AI-to-robot control are not yet verified.
- Report actual tests, measured behavior, and reproducible errors; never mark work complete or claim safe operation without evidence and owner sign-off.