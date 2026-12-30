#include "Features/RemoteControl/StackSampler.h"

#include <atomic>
#include <chrono>
#include <format>
#include <memory>
#include <mutex>
#include <thread>

namespace StackSampler
{
	namespace
	{
		using Clock = std::chrono::steady_clock;

		constexpr std::uint32_t kMaxDepth = 48;
		constexpr std::uint32_t kMaxSamplesPerFrame = 1024;
		constexpr std::size_t kMaxSlowFrames = 400;

		struct Stack
		{
			std::uint32_t depth = 0;
			std::uint64_t address[kMaxDepth]{};
		};

		struct Sampler
		{
			std::mutex mutex;  // everything below but the atomics
			std::vector<Stack> current;
			std::uint32_t currentCount = 0;
			std::vector<SlowFrame> slow;
			Clock::time_point start;
			Clock::time_point frameStart;
			double thresholdMs = 0.0;
			HANDLE thread = nullptr;
			std::atomic<bool> running = false;
			std::jthread worker;
		};

		Sampler& Get()
		{
			static auto* sampler = new Sampler();
			return *sampler;
		}

		// No allocation or C++ objects: the suspended thread may hold the heap lock
		std::uint32_t Unwind(CONTEXT& a_context, std::uint64_t* a_out)
		{
			std::uint32_t depth = 0;
			__try {
				while (depth < kMaxDepth && a_context.Rip) {
					a_out[depth++] = a_context.Rip;
					DWORD64 base = 0;
					auto* function = RtlLookupFunctionEntry(a_context.Rip, &base, nullptr);
					if (function) {
						void* handlerData = nullptr;
						DWORD64 frame = 0;
						RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, a_context.Rip, function, &a_context, &handlerData, &frame, nullptr);
					} else {
						a_context.Rip = *reinterpret_cast<DWORD64*>(a_context.Rsp);
						a_context.Rsp += 8;
					}
				}
			} __except (EXCEPTION_EXECUTE_HANDLER) {
			}
			return depth;
		}

		void SampleOnce(Sampler& a_sampler)
		{
			const std::scoped_lock lock(a_sampler.mutex);
			if (!a_sampler.thread || a_sampler.currentCount >= a_sampler.current.size())
				return;
			auto& stack = a_sampler.current[a_sampler.currentCount];
			if (SuspendThread(a_sampler.thread) == static_cast<DWORD>(-1))
				return;
			CONTEXT context{};
			context.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
			stack.depth = GetThreadContext(a_sampler.thread, &context) ? Unwind(context, stack.address) : 0;
			ResumeThread(a_sampler.thread);
			if (stack.depth)
				++a_sampler.currentCount;
		}
	}

	bool Start(double a_thresholdMs)
	{
		auto& sampler = Get();
		if (sampler.running.exchange(true))
			return false;
		if (sampler.worker.joinable())
			sampler.worker.join();
		{
			const std::scoped_lock lock(sampler.mutex);
			sampler.current.assign(kMaxSamplesPerFrame, Stack{});
			sampler.currentCount = 0;
			sampler.slow.clear();
			sampler.thresholdMs = a_thresholdMs;
			sampler.start = sampler.frameStart = Clock::now();
		}
		sampler.worker = std::jthread([&sampler](std::stop_token a_stop) {
			SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
			while (!a_stop.stop_requested()) {
				std::this_thread::sleep_for(std::chrono::milliseconds(1));
				SampleOnce(sampler);
			}
		});
		return true;
	}

	void Stop()
	{
		auto& sampler = Get();
		if (!sampler.running)
			return;
		sampler.worker.request_stop();
		sampler.worker.join();
		{
			const std::scoped_lock lock(sampler.mutex);
			if (sampler.thread)
				CloseHandle(sampler.thread);
			sampler.thread = nullptr;
		}
		sampler.running = false;
	}

	std::vector<SlowFrame> Read()
	{
		auto& sampler = Get();
		const std::scoped_lock lock(sampler.mutex);
		return sampler.slow;
	}

	std::string Describe(std::uint64_t a_address)
	{
		HMODULE module = nullptr;
		if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, reinterpret_cast<LPCWSTR>(a_address), &module))
			return std::format("{:X}", a_address);
		char path[MAX_PATH]{};
		GetModuleFileNameA(module, path, MAX_PATH);
		const char* name = std::strrchr(path, '\\');
		return std::format("{}+{:X}", name ? name + 1 : path, a_address - reinterpret_cast<std::uint64_t>(module));
	}

	void OnPresentEnd()
	{
		auto& sampler = Get();
		if (!sampler.running.load(std::memory_order_relaxed))
			return;
		const std::scoped_lock lock(sampler.mutex);
		const auto now = Clock::now();
		if (!sampler.thread) {
			sampler.thread = OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION, FALSE, GetCurrentThreadId());
		} else if (const double ms = std::chrono::duration<double, std::milli>(now - sampler.frameStart).count(); ms >= sampler.thresholdMs && sampler.slow.size() < kMaxSlowFrames) {
			auto& frame = sampler.slow.emplace_back();
			frame.endSeconds = std::chrono::duration<double>(now - sampler.start).count();
			frame.frameMs = ms;
			frame.stacks.reserve(sampler.currentCount);
			for (std::uint32_t i = 0; i < sampler.currentCount; ++i)
				frame.stacks.emplace_back(sampler.current[i].address, sampler.current[i].address + sampler.current[i].depth);
		}
		sampler.currentCount = 0;
		sampler.frameStart = now;
	}
}
