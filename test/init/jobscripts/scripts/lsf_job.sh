#!/bin/bash
#BSUB -J lsfjob
#BSUB -q normal
#BSUB -W 4:00
lmp -in in.lmp
