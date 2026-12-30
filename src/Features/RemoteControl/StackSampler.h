#pragma once

#include <cstdint>
#include <string>
#include <vector>

/**
 * @brief Samples the Present thread's call stack about once a millisecond and keeps the samples of slow frames only.
 *
 * A development tool: it suspends the thread for a few microseconds per sample. Idle until Start.
 */
namespace StackSampler
{
	/** @brief One slow frame and the stacks taken during it, innermost address first. */
	struct SlowFrame
	{
		double endSeconds = 0.0; /**< @brief Since Start. */
		double frameMs = 0.0;
		std::vector<std::vector<std::uint64_t>> stacks;
	};

	/** @brief Starts sampling; false while a run is active. */
	bool Start(double a_thresholdMs);
	/** @brief Ends the run and waits for the sampling thread. */
	void Stop();
	/** @brief The slow frames of the latest run. */
	std::vector<SlowFrame> Read();
	/** @brief "module.dll+offset" for an address, or the bare address outside any module. */
	std::string Describe(std::uint64_t a_address);
	/** @brief Render thread, once per Present, after it returns. */
	void OnPresentEnd();
}
