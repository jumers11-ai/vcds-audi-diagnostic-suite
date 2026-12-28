using System.Windows.Input;

namespace WWDIAG.Application.Mvvm;

/// <summary>Synchronous command. Call <see cref="RaiseCanExecuteChanged"/> when the inputs of canExecute change.</summary>
public sealed class RelayCommand : ICommand
{
    private readonly Action<object?> _execute;
    private readonly Func<object?, bool>? _canExecute;

    public RelayCommand(Action execute, Func<bool>? canExecute = null)
        : this(_ => execute(), canExecute == null ? null : new Func<object?, bool>(_ => canExecute()))
    {
    }

    public RelayCommand(Action<object?> execute, Func<object?, bool>? canExecute = null)
    {
        _execute = execute;
        _canExecute = canExecute;
    }

    public event EventHandler? CanExecuteChanged;

    public bool CanExecute(object? parameter)
    {
        return _canExecute == null || _canExecute(parameter);
    }

    public void Execute(object? parameter)
    {
        _execute(parameter);
    }

    public void RaiseCanExecuteChanged()
    {
        CanExecuteChanged?.Invoke(this, EventArgs.Empty);
    }
}

/// <summary>
/// Asynchronous command that never blocks the UI thread. While it runs it is disabled, <see cref="IsRunning"/> is true,
/// and <see cref="Cancel"/> signals its <see cref="CancellationToken"/>. Any exception is handed to <c>onError</c>
/// (the page shows a structured, user-friendly message) — nothing escapes from the async void entry point.
/// </summary>
public sealed class AsyncRelayCommand : ObservableObject, ICommand
{
    private readonly Func<object?, CancellationToken, Task> _execute;
    private readonly Func<object?, bool>? _canExecute;
    private readonly Action<Exception> _onError;
    private CancellationTokenSource? _cts;
    private bool _isRunning;

    public AsyncRelayCommand(Func<CancellationToken, Task> execute, Action<Exception> onError, Func<bool>? canExecute = null)
        : this((_, ct) => execute(ct), onError, canExecute == null ? null : new Func<object?, bool>(_ => canExecute()))
    {
    }

    public AsyncRelayCommand(Func<object?, CancellationToken, Task> execute, Action<Exception> onError, Func<object?, bool>? canExecute = null)
    {
        _execute = execute;
        _onError = onError;
        _canExecute = canExecute;
    }

    public event EventHandler? CanExecuteChanged;

    public bool IsRunning
    {
        get => _isRunning;
        private set
        {
            if (SetProperty(ref _isRunning, value))
            {
                RaiseCanExecuteChanged();
            }
        }
    }

    public bool CanExecute(object? parameter)
    {
        return !IsRunning && (_canExecute == null || _canExecute(parameter));
    }

    public async void Execute(object? parameter)
    {
        await ExecuteAsync(parameter);
    }

    public async Task ExecuteAsync(object? parameter = null)
    {
        if (!CanExecute(parameter))
        {
            return;
        }

        _cts = new CancellationTokenSource();
        IsRunning = true;
        try
        {
            await _execute(parameter, _cts.Token);
        }
        catch (OperationCanceledException)
        {
            // cancelled by the user: not an error
        }
        catch (Exception ex)
        {
            _onError(ex);
        }
        finally
        {
            var cts = _cts;
            _cts = null;
            cts?.Dispose();
            IsRunning = false;
        }
    }

    public void Cancel()
    {
        _cts?.Cancel();
    }

    public void RaiseCanExecuteChanged()
    {
        CanExecuteChanged?.Invoke(this, EventArgs.Empty);
    }
}
