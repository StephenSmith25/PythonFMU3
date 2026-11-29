# Lets you build the native wrapper from the repository root, with the presets in
# CMakePresets.json:  cmake --workflow --preset release
# The wrapper's own project is pythonfmu3/pythonfmu-export/, which CI, the Docker build and
# the plain `cmake -S pythonfmu3/pythonfmu-export` commands use directly.
cmake_minimum_required(VERSION 3.10)
project(pythonfmu3 LANGUAGES NONE)
add_subdirectory(pythonfmu3/pythonfmu-export)
