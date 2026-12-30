#include "Features/RemoteControl/StackSampler.h"

#include <Psapi.h>

#include <algorithm>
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

		/// The unwind table of one loaded module
		struct ModuleTable
		{
			std::uint64_t base = 0;
			std::uint64_t end = 0;
			const RUNTIME_FUNCTION* functions = nullptr;
			std::uint32_t count = 0;
		};

		struct Sampler
		{
			std::mutex control;  // one Start or Stop at a time
			std::mutex mutex;  // everything below but the atomics
			std::vector<Stack> current;
			std::uint32_t currentCount = 0;
			std::vector<SlowFrame> slow;
			std::vector<ModuleTable> modules;  // sorted by base, taken at Start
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

		std::vector<ModuleTable> SnapshotModules()
		{
			std::vector<HMODULE> handles(1024);
			DWORD bytes = 0;
			if (!EnumProcessModules(GetCurrentProcess(), handles.data(), static_cast<DWORD>(handles.size() * sizeof(HMODULE)), &bytes))
				return {};
			handles.resize(std::min<std::size_t>(handles.size(), bytes / sizeof(HMODULE)));

			std::vector<ModuleTable> modules;
			for (const auto handle : handles) {
				const auto base = reinterpret_cast<std::uint64_t>(handle);
				const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(base);
				const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
				const auto& directory = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXCEPTION];
				modules.push_back({ base, base + nt->OptionalHeader.SizeOfImage, reinterpret_cast<const RUNTIME_FUNCTION*>(base + directory.VirtualAddress),
					directory.VirtualAddress ? static_cast<std::uint32_t>(directory.Size / sizeof(RUNTIME_FUNCTION)) : 0 });
			}
			std::ranges::sort(modules, {}, &ModuleTable::base);
			return modules;
		}

		// RtlLookupFunctionEntry takes a lock the suspended thread may hold, so the tables are searched here instead
		const RUNTIME_FUNCTION* FindFunction(const ModuleTable* a_modules, std::size_t a_count, std::uint64_t a_address, std::uint64_t& a_base)
		{
			const auto* module = std::upper_bound(a_modules, a_modules + a_count, a_address, [](std::uint64_t a_value, const ModuleTable& a_module) { return a_value < a_module.base; });
			if (module == a_modules || a_address >= (--module)->end)
				return nullptr;
			const auto offset = static_cast<DWORD>(a_address - module->base);
			const auto* function = std::upper_bound(module->functions, module->functions + module->count, offset, [](DWORD a_value, const RUNTIME_FUNCTION& a_function) { return a_value < a_function.BeginAddress; });
			if (function == module->functions || offset >= (--function)->EndAddress)
				return nullptr;
			a_base = module->base;
			return function;
		}

		// No allocation, locks or C++ objects: the suspended thread may hold the heap or loader lock
		std::uint32_t Unwind(CONTEXT& a_context, std::uint64_t* a_out, const ModuleTable* a_modules, std::size_t a_moduleCount)
		{
			std::uint32_t depth = 0;
			__try {
				while (depth < kMaxDepth && a_context.Rip) {
					a_out[depth++] = a_context.Rip;
					std::uint64_t base = 0;
					const auto* function = FindFunction(a_modules, a_moduleCount, a_context.Rip, base);
					if (function) {
						void* handlerData = nullptr;
						DWORD64 frame = 0;
						RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, a_context.Rip, const_cast<RUNTIME_FUNCTION*>(function), &a_context, &handlerData, &frame, nullptr);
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
			stack.depth = GetThreadContext(a_sampler.thread, &context) ? Unwind(context, stack.address, a_sampler.modules.data(), a_sampler.modules.size()) : 0;
			ResumeThread(a_sampler.thread);
			if (stack.depth)
				++a_sampler.currentCount;
		}
	}

	bool Start(double a_thresholdMs)
	{
		auto& sampler = Get();
		const std::scoped_lock control(sampler.control);
		if (sampler.running.exchange(true))
			return false;
		if (sampler.worker.joinable())
			sampler.worker.join();
		{
			const std::scoped_lock lock(sampler.mutex);
			sampler.current.assign(kMaxSamplesPerFrame, Stack{});
			sampler.currentCount = 0;
			sampler.slow.clear();
			sampler.modules = SnapshotModules();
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
		const std::scoped_lock control(sampler.control);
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
