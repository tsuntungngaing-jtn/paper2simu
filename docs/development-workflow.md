# Development workflow for the distributed Skill

Check the installed Skill, running server and source revision separately. Keep private operation records outside the package. Use a clean checkout for code changes. Find the matching project task before creating a new one. Follow [the repository workflow](https://github.com/tsuntungngaing-jtn/paper2simu/blob/main/docs/trellis/development-workflow.md) for development only. Missing development tools never block authorized solver work.

For a maintenance release, retain the original scope and reproduce failures on fixtures first. Run affected offline tests and check the published archive against its manifest. Record pending site operations separately. Do not run vendor solvers, publish data, replace active workers or change existing jobs as a side effect of development.
