#ifndef PHINE_PLUGINS_UE_IMAGE_BUILD_HH_
#define PHINE_PLUGINS_UE_IMAGE_BUILD_HH_

#include <cstdio>
#include <cstdlib>
#include <string>
#include <sys/wait.h>

namespace phine_plugins {
namespace ue_image {

struct Result {
    bool ready;
    std::string message;
};

inline std::string commandStatus(int status) {
    if (status == -1) return "could not execute command";
    if (WIFEXITED(status))
	return "exit status " + std::to_string(WEXITSTATUS(status));
    if (WIFSIGNALED(status))
	return "signal " + std::to_string(WTERMSIG(status));
    return "unexpected command status " + std::to_string(status);
}

// Keep this helper independent of Gazebo so failure paths can be tested
// without starting a world or touching the real Docker daemon.
inline Result ensure(const std::string &build_command) {
    const char *configured = std::getenv("ROBOSIM_UE_BUILD_POLICY");
    const std::string policy = configured ? configured : "missing";
    if (policy != "missing" && policy != "always")
	return {false, "Invalid ROBOSIM_UE_BUILD_POLICY: " + policy +
			   ". Expected missing or always; UE was not started."};

    if (policy == "missing") {
	// A successful empty list means absent. Unlike a failed image inspect,
	// this distinguishes absence from daemon/permission/CLI errors.
	FILE *images = popen(
	    "docker image ls --quiet --filter reference=ue_amr:latest", "r");
	if (!images)
	    return {false, "Could not check ue_amr:latest; UE was not started."};
	std::string output;
	char buffer[256];
	while (std::fgets(buffer, sizeof(buffer), images)) output += buffer;
	const bool read_error = std::ferror(images);
	const int status = pclose(images);
	if (read_error || status != 0)
	    return {false, "Could not check ue_amr:latest (" +
			       commandStatus(status) + "); UE was not started."};
	if (output.find_first_not_of(" \t\r\n") != std::string::npos)
	    return {true, "Reusing local ue_amr:latest; skipped UE image build. "
			  "Set ROBOSIM_UE_BUILD_POLICY=always to rebuild."};
    }

    const int status = std::system(build_command.c_str());
    if (status != 0)
	return {false, "UE image build failed (" + commandStatus(status) +
			   "); UE was not started."};
    return {true, "UE image build completed: ue_amr:latest."};
}

}  // namespace ue_image
}  // namespace phine_plugins

#endif  // PHINE_PLUGINS_UE_IMAGE_BUILD_HH_
