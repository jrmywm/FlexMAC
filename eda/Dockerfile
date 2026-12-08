# Local reproduction environment matching the ubuntu-24.04 CI runners:
# the same apt Yosys 0.33, Icarus 12.0 and Verilator 5.020, Python 3.12 and the
# pinned model requirements. OpenSTA/CUDD are built at the pinned commits by the
# repository's own script into a named volume (see docs/table_study.md).
#
#   docker build -t flexmac-eda -f eda/Dockerfile .
#   docker run --rm -v "$PWD:/work" -v flexmac-tools:/work/.tools flexmac-eda bash scripts/build_timing_tools.sh
#   docker run --rm -v "$PWD:/work" -v flexmac-tools:/work/.tools \
#       -e STA=/work/.tools/OpenSTA/build/sta flexmac-eda python scripts/map_table_study.py
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install --no-install-recommends -y \
    python3 python3-venv python-is-python3 git ca-certificates \
    yosys iverilog verilator g++ make cmake autoconf automake libtool flex libfl-dev bison swig \
    tcl-dev zlib1g-dev libeigen3-dev libfmt-dev && rm -rf /var/lib/apt/lists/*
COPY model/requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
ENV PATH=/opt/venv/bin:$PATH
RUN git config --global --add safe.directory '*'
WORKDIR /work
