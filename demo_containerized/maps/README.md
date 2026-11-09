# Persistent mapping output

This directory is mounted at `/maps` in UE and RCC. Run `./mapping.sh save NAME`
from the demo directory to save the live UE map received at RCC. Keep the YAML
and its PGM together. `./mapping.sh navigation NAME` loads that saved map in UE.

Starting in a new world/spawn may require RViz **2D Pose Estimate** during navigation.
The saved occupancy grid is for navigation; it is not a serialized SLAM pose graph.
Saved navigation map YAML/PGM pairs (and map PNGs) are included in the research
backup repository. Other generated files, including serialized SLAM pose graphs,
stay local by default. `mapping.sh` never overwrites an existing map basename.
