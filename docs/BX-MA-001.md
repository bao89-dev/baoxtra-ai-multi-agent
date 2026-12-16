# Independent CI verification

Run from a reviewed checkout of this repository. Use a read-only token with Actions and Contents read access.

    python -m agency.cli verify-ci --repo bao89-dev/baoxtra-ai-multi-agent \
        --commit <40-character-lowercase-sha> --run-id <push-run-id> --output out/verification.json

Exit 1 means BLOCKED. Require a successful first-attempt push or workflow_dispatch. Use a fresh dispatch for a rerun because artifact metadata does not identify an attempt. Pull request test merges can differ from head SHA. Verify the corresponding push instead. The allowlisted workflow digest uses Git blob bytes with LF endings.

The workflow_run listener becomes active on the default branch only. It uses trusted default-branch code with read-only permissions. Its result belongs to the default branch context and is not a required PR check. Before merge, verify manually from a reviewed checkout. Never check out untrusted source with the listener token.

CI_METADATA_VERIFIED requires both jobs, the exact workflow, GitHub's archive digest and a successful nonzero unittest summary. The log hash is computed separately. Limits are 8 MiB per response and log. Changes to CI require explicit policy review. Test authors can influence log contents. This result does not attest coverage, authorize release, or promote local evidence.
