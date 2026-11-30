# CPU image with both environments. Build from the repo root:
#   docker build -f docker/Dockerfile -t mds-env:cpu .
# Pin the base image by digest when freezing for publication.
FROM mambaorg/micromamba:2.0.5

COPY --chown=$MAMBA_USER:$MAMBA_USER envs/ /tmp/envs/
RUN micromamba create -y -n mds-md   -f /tmp/envs/md-cpu.yml --channel-priority strict \
 && micromamba create -y -n mds-dock -f /tmp/envs/dock.yml   --channel-priority strict \
 && micromamba clean -a -y

COPY --chown=$MAMBA_USER:$MAMBA_USER . /opt/mds-env-setup
WORKDIR /opt/mds-env-setup
# Build-time verification: the image fails to build if any required tool is broken.
# Note: GROMACS here is the portable conda-forge build; verify.py reports if the host CPU
# could use a faster SIMD level (rebuild with Dockerfile.gpu or --build-gromacs).
RUN micromamba run -n mds-dock python scripts/detect_env.py --json > env_report.json \
 && micromamba run -n mds-dock python scripts/verify.py --report verify_report.json

ENV PATH=/opt/conda/envs/mds-md/bin:/opt/conda/envs/mds-dock/bin:$PATH
WORKDIR /work
