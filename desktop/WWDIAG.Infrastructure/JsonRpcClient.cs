using System.Collections.Concurrent;
using System.Text.Json;
using WWDIAG.Core.Models;

namespace WWDIAG.Infrastructure;

/// <summary>
/// JSON-RPC 2.0 over a text stream, one JSON object per line (the engine's stdio protocol).
/// Requests are matched to responses by id; notifications ("event") are raised on the read-loop thread,
/// so subscribers must be quick and marshal to the UI thread themselves.
/// </summary>
public sealed class JsonRpcClient : IAsyncDisposable
{
    private readonly TextReader _reader;
    private readonly TextWriter _writer;
    private readonly SemaphoreSlim _writeLock = new SemaphoreSlim(1, 1);
    private readonly ConcurrentDictionary<long, TaskCompletionSource<JsonElement>> _pending = new();
    private readonly Task _readLoop;
    private long _nextId;
    private int _closed;

    public JsonRpcClient(TextReader reader, TextWriter writer)
    {
        _reader = reader;
        _writer = writer;
        _readLoop = Task.Run(ReadLoopAsync);
    }

    /// <summary>The "params" object of every notification the engine sends.</summary>
    public event Action<JsonElement>? NotificationReceived;

    /// <summary>Raised once when the stream ends (engine exited or pipe broken).</summary>
    public event Action? Closed;

    public bool IsClosed => Volatile.Read(ref _closed) != 0;

    public async Task<JsonElement> CallAsync(string method, IDictionary<string, object?>? parameters = null, CancellationToken ct = default)
    {
        if (IsClosed)
        {
            throw EngineGone();
        }

        var id = Interlocked.Increment(ref _nextId);
        var tcs = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        _pending[id] = tcs;

        var message = new Dictionary<string, object?>
        {
            ["jsonrpc"] = "2.0",
            ["id"] = id,
            ["method"] = method,
            ["params"] = parameters ?? new Dictionary<string, object?>(),
        };
        var line = JsonSerializer.Serialize(message);

        try
        {
            await _writeLock.WaitAsync(ct).ConfigureAwait(false);
            try
            {
                await _writer.WriteLineAsync(line).ConfigureAwait(false);
                await _writer.FlushAsync().ConfigureAwait(false);
            }
            finally
            {
                _writeLock.Release();
            }
        }
        catch (IOException)
        {
            _pending.TryRemove(id, out _);
            throw EngineGone();
        }
        catch (ObjectDisposedException)
        {
            _pending.TryRemove(id, out _);
            throw EngineGone();
        }
        catch
        {
            _pending.TryRemove(id, out _);
            throw;
        }

        using var registration = ct.Register(() =>
        {
            if (_pending.TryRemove(id, out var waiting))
            {
                waiting.TrySetCanceled(ct);
            }
        });
        return await tcs.Task.ConfigureAwait(false);
    }

    private async Task ReadLoopAsync()
    {
        try
        {
            string? line;
            while ((line = await _reader.ReadLineAsync().ConfigureAwait(false)) != null)
            {
                if (line.Length == 0)
                {
                    continue;
                }

                JsonElement root;
                try
                {
                    using var doc = JsonDocument.Parse(line);
                    root = doc.RootElement.Clone();
                }
                catch (JsonException)
                {
                    continue; // not a protocol line; ignore
                }

                Dispatch(root);
            }
        }
        catch (IOException)
        {
        }
        catch (ObjectDisposedException)
        {
        }
        finally
        {
            Shutdown();
        }
    }

    private void Dispatch(JsonElement root)
    {
        if (root.TryGetProperty("id", out var idElement) && idElement.ValueKind == JsonValueKind.Number)
        {
            if (!_pending.TryRemove(idElement.GetInt64(), out var waiting))
            {
                return;
            }

            if (root.TryGetProperty("error", out var error))
            {
                waiting.TrySetException(ToException(error));
            }
            else if (root.TryGetProperty("result", out var result))
            {
                waiting.TrySetResult(result);
            }
            else
            {
                waiting.TrySetResult(default);
            }
        }
        else if (root.TryGetProperty("method", out var method) && method.GetString() == "event"
                 && root.TryGetProperty("params", out var parameters))
        {
            try
            {
                NotificationReceived?.Invoke(parameters);
            }
            catch
            {
                // a faulty subscriber must never stop the read loop
            }
        }
    }

    private static EngineException ToException(JsonElement error)
    {
        EngineError? detail = null;
        if (error.TryGetProperty("data", out var data) && data.ValueKind == JsonValueKind.Object)
        {
            detail = EngineJson.Deserialize<EngineError>(data);
        }

        if (detail == null)
        {
            var message = error.TryGetProperty("message", out var m) ? m.GetString() ?? "" : "";
            detail = EngineError.Local("E_INTERNAL", "Unexpected engine error", message, "The engine returned an error without details.",
                "Open the Logs page and retry.");
        }

        return new EngineException(detail);
    }

    internal static EngineException EngineGone()
    {
        return new EngineException(EngineError.Local(
            "E_ENGINE_EXITED",
            "The diagnostic engine is not running",
            "The connection to the engine process was lost.",
            "The engine process exited or its output stream closed.",
            "Restart the application. If it keeps happening, open the Logs page or run 'python -m wwdiag serve' to see the error."));
    }

    private void Shutdown()
    {
        if (Interlocked.Exchange(ref _closed, 1) != 0)
        {
            return;
        }

        foreach (var key in _pending.Keys.ToList())
        {
            if (_pending.TryRemove(key, out var waiting))
            {
                waiting.TrySetException(EngineGone());
            }
        }

        try
        {
            Closed?.Invoke();
        }
        catch
        {
            // ignore subscriber failures
        }
    }

    public async ValueTask DisposeAsync()
    {
        try
        {
            _writer.Close(); // EOF on the engine's stdin makes it shut down
        }
        catch
        {
            // already closed
        }

        var finished = await Task.WhenAny(_readLoop, Task.Delay(TimeSpan.FromSeconds(3))).ConfigureAwait(false);
        if (finished == _readLoop)
        {
            await _readLoop.ConfigureAwait(false);
        }
    }
}
