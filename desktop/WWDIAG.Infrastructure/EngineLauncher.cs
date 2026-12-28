using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;
using WWDIAG.Core.Models;

namespace WWDIAG.Infrastructure;

/// <summary>How to start the engine: interpreter, arguments, working directory and environment.</summary>
public sealed record EngineLaunch(string FileName, IReadOnlyList<string> Arguments, string WorkingDirectory,
    IReadOnlyDictionary<string, string> Environment);

/// <summary>Finds a Python 3.10+ interpreter and the engine folder (repository layout: engine/wwdiag).</summary>
public static class EngineLocator
{
    public const string PythonVariable = "WWDIAG_PYTHON";
    public const string EngineDirVariable = "WWDIAG_ENGINE_DIR";
    public const string HomeVariable = "WWDIAG_HOME";

    public static EngineLaunch Locate(string? pythonOverride = null, string? engineDirOverride = null)
    {
        var engineDir = engineDirOverride
                        ?? System.Environment.GetEnvironmentVariable(EngineDirVariable)
                        ?? FindEngineDirectory(AppContext.BaseDirectory);
        if (string.IsNullOrEmpty(engineDir) || !File.Exists(Path.Combine(engineDir, "wwdiag", "__init__.py")))
        {
            throw new EngineException(EngineError.Local(
                "E_ENGINE_NOT_FOUND",
                "The diagnostic engine was not found",
                "The 'engine/wwdiag' folder could not be located next to the application.",
                "WWDIAG runs its diagnostics in a Python engine that ships in the 'engine' folder of the repository.",
                "Run the app from a full checkout, or set the WWDIAG_ENGINE_DIR environment variable to the 'engine' folder."));
        }

        var python = FindPython(pythonOverride ?? System.Environment.GetEnvironmentVariable(PythonVariable));
        if (python == null)
        {
            throw new EngineException(EngineError.Local(
                "E_PYTHON_NOT_FOUND",
                "Python 3.10 or newer was not found",
                "The engine needs a Python interpreter to run.",
                "None of 'py -3', 'python' or 'python3' is a Python 3.10+ interpreter (the Microsoft Store stub does not count).",
                "Install Python 3.10+ from python.org, run 'pip install -r engine/requirements.txt', or set WWDIAG_PYTHON to the interpreter path."));
        }

        var arguments = new List<string>(python.Value.Prefix) { "-m", "wwdiag", "serve" };
        var environment = new Dictionary<string, string>
        {
            ["PYTHONPATH"] = engineDir,
            ["PYTHONIOENCODING"] = "utf-8",
            ["PYTHONUTF8"] = "1",
            ["PYTHONDONTWRITEBYTECODE"] = "1",
        };
        return new EngineLaunch(python.Value.FileName, arguments, engineDir, environment);
    }

    public static string? FindEngineDirectory(string startDirectory)
    {
        var dir = new DirectoryInfo(startDirectory);
        while (dir != null)
        {
            var candidate = Path.Combine(dir.FullName, "engine");
            if (File.Exists(Path.Combine(candidate, "wwdiag", "__init__.py")))
            {
                return candidate;
            }

            dir = dir.Parent;
        }

        return null;
    }

    public static (string FileName, string[] Prefix)? FindPython(string? overridePath)
    {
        var candidates = new List<(string FileName, string[] Prefix)>();
        if (!string.IsNullOrWhiteSpace(overridePath))
        {
            candidates.Add((overridePath!, Array.Empty<string>()));
        }
        else
        {
            candidates.Add(("py", new[] { "-3" }));
            candidates.Add(("python", Array.Empty<string>()));
            candidates.Add(("python3", Array.Empty<string>()));
        }

        foreach (var candidate in candidates)
        {
            if (IsPython310(candidate.FileName, candidate.Prefix))
            {
                return candidate;
            }
        }

        return null;
    }

    private static bool IsPython310(string fileName, string[] prefix)
    {
        try
        {
            var info = new ProcessStartInfo
            {
                FileName = fileName,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            foreach (var argument in prefix)
            {
                info.ArgumentList.Add(argument);
            }

            info.ArgumentList.Add("--version");
            using var process = Process.Start(info);
            if (process == null)
            {
                return false;
            }

            if (!process.WaitForExit(5000))
            {
                process.Kill();
                return false;
            }

            var text = process.StandardOutput.ReadToEnd() + process.StandardError.ReadToEnd();
            var match = Regex.Match(text, @"Python\s+3\.(\d+)");
            return match.Success && int.Parse(match.Groups[1].Value) >= 10;
        }
        catch (Win32Exception)
        {
            return false;
        }
        catch (InvalidOperationException)
        {
            return false;
        }
    }
}

/// <summary>Owns the engine child process and the JSON-RPC channel to it.</summary>
public sealed class EngineProcessHost : IAsyncDisposable
{
    private readonly Process _process;
    private readonly Queue<string> _stderr = new Queue<string>();

    private EngineProcessHost(Process process, JsonRpcClient rpc)
    {
        _process = process;
        Rpc = rpc;
    }

    public JsonRpcClient Rpc { get; }

    public static EngineProcessHost Start(EngineLaunch launch)
    {
        var info = new ProcessStartInfo
        {
            FileName = launch.FileName,
            WorkingDirectory = launch.WorkingDirectory,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = new UTF8Encoding(false),
            StandardErrorEncoding = new UTF8Encoding(false),
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        foreach (var argument in launch.Arguments)
        {
            info.ArgumentList.Add(argument);
        }

        foreach (var pair in launch.Environment)
        {
            info.Environment[pair.Key] = pair.Value;
        }

        Process process;
        try
        {
            process = Process.Start(info) ?? throw new InvalidOperationException("The process did not start.");
        }
        catch (Exception ex) when (ex is Win32Exception || ex is InvalidOperationException)
        {
            throw new EngineException(EngineError.Local(
                "E_ENGINE_START",
                "The diagnostic engine could not be started",
                "Starting '" + launch.FileName + "' failed.",
                ex.Message,
                "Check that Python is installed and that the engine requirements are installed (pip install -r engine/requirements.txt).",
                ex.ToString()));
        }

        process.StandardInput.NewLine = "\n";
        process.StandardInput.AutoFlush = true;
        var rpc = new JsonRpcClient(process.StandardOutput, process.StandardInput);
        var host = new EngineProcessHost(process, rpc);
        process.ErrorDataReceived += (_, e) => host.RememberStderr(e.Data);
        process.BeginErrorReadLine();
        return host;
    }

    private void RememberStderr(string? line)
    {
        if (line == null)
        {
            return;
        }

        lock (_stderr)
        {
            _stderr.Enqueue(line);
            while (_stderr.Count > 200)
            {
                _stderr.Dequeue();
            }
        }
    }

    /// <summary>Last lines the engine wrote to stderr (technical detail for the Logs page).</summary>
    public IReadOnlyList<string> RecentStderr()
    {
        lock (_stderr)
        {
            return _stderr.ToList();
        }
    }

    public async ValueTask DisposeAsync()
    {
        await Rpc.DisposeAsync().ConfigureAwait(false);
        try
        {
            if (!_process.WaitForExit(3000))
            {
                _process.Kill(true);
            }
        }
        catch (InvalidOperationException)
        {
            // already gone
        }

        _process.Dispose();
    }
}
