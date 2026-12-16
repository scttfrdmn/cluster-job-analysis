# Test environment for scheduler-job-export: no scheduler needed.
#
# Rocky Linux 8 has bash 4.4 and Python 3.6, the oldest versions the scripts
# support. tests/docker/mock-bin/<scheduler>/ holds mock scheduler commands
# that print the fixtures in tests/fixtures. See TESTING.md, "Docker".
#
#   docker compose run --rm tests                 # every test suite
#   docker compose run --rm slurm                 # SLURM exporters, end to end
#   docker compose run --rm slurm ./export_with_users.sh 2024-01-15 2024-01-15

FROM rockylinux:8

RUN dnf install -y bash python3 git npm diffutils findutils \
    && dnf clean all

# bats-core isn't in the RHEL 8 repositories
RUN npm install -g bats@1.11.0

# Run as a regular user: the exporters' permission checks expect one
RUN useradd --create-home tester && mkdir /repo && chown tester:tester /repo
WORKDIR /repo
COPY --chown=tester:tester . .
USER tester

CMD ["bash", "-c", "./run_unit_tests.sh && bats tests/ && ./test_exports.sh && ./security_tests.sh && tests/docker/smoke.sh all"]
