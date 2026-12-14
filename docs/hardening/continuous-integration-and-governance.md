# Continuous Integration and Repository Governance

## Independent Python CI

Independent Python quality gates execute on pull
requests and pushes to main.

Dependency lockfile consistency, static analysis,
automated testing and package builds are verified
without requiring cloud credentials.

## Branch Protection

The Protect main ruleset requires pull requests,
successful Python quality gates and an up to date
branch before merging.

Force pushes and branch deletions are explicitly prohibited.

## Enforcement Experiment

A deliberately failing test was introduced on an
isolated experimental branch to evaluate mandatory
CI enforcement.

The workflow failed successfully and a merge was
blocked as expected.

The experimental test was subsequently removed.