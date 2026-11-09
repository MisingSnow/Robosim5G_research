#!/usr/bin/env bash
set -e

cd images/simulation
docker build -t simulation .
cd ../..
cd images
docker build -t rcc -f rcc/Dockerfile .
cd ..
cd images/dds_discovery_server
docker build -t dds_discovery_server .
cd ../..
