using System.Collections.ObjectModel;
using WWDIAG.Application.Mvvm;
using WWDIAG.Application.Services;
using WWDIAG.Core.Abstractions;
using WWDIAG.Core.Models;

namespace WWDIAG.Application.ViewModels;

public sealed class NavItem : ObservableObject
{
    private bool _isSelected;

    public NavItem(string pageId, string title, string icon)
    {
        PageId = pageId;
        Title = title;
        Icon = icon;
    }

    public string PageId { get; }
    public string Title { get; }
    public string Icon { get; }

    public bool IsSelected
    {
        get => _isSelected;
        set => SetProperty(ref _isSelected, value);
    }
}

public sealed class ToastMessage
{
    public ToastMessage(string text, bool isError)
    {
        Text = text;
        IsError = isError;
    }

    public string Text { get; }
    public bool IsError { get; }
}

/// <summary>
/// The application shell. The sidebar is not hard-coded: a page appears only when the capability registry
/// (docs/wwdiag/capabilities.json, produced by the audit) lists at least one function that works today for it.
/// </summary>
public sealed class ShellViewModel : ObservableObject, INavigator
{
    /// <summary>Order of the sidebar; pages missing from the registry's availability are left out.</summary>
    public static readonly string[] PageOrder =
    {
        "dashboard", "connection", "vehicle", "scan", "live", "dtc", "sessions", "library", "emulator", "logs", "roadmap",
    };

    private static readonly HashSet<string> AlwaysVisible = new HashSet<string> { "dashboard", "roadmap", "logs" };

    private readonly IEngineApi _api;
    private readonly IUiDispatcher _ui;
    private readonly Dictionary<string, PageViewModel> _pages = new Dictionary<string, PageViewModel>();
    private PageViewModel? _currentPage;
    private string _engineState = Strings.EngineStarting;
    private bool _engineReady;
    private UserFacingError? _startupError;
    private ToastMessage? _toast;

    public ShellViewModel(IEngineApi api, IUiDispatcher ui, WorkspaceState workspace, IEnumerable<PageViewModel> pages)
    {
        _api = api;
        _ui = ui;
        Workspace = workspace;
        foreach (var page in pages)
        {
            _pages[page.Id] = page;
        }

        NavigateCommand = new RelayCommand(parameter =>
        {
            if (parameter is string pageId)
            {
                Navigate(pageId);
            }
        });
        RetryCommand = new AsyncRelayCommand(_ => InitializeAsync(), ex => StartupError = ErrorPresenter.Present(ex));
        DismissToastCommand = new RelayCommand(() => Toast = null);

        _api.EventReceived += OnEngineEvent;
        _api.EngineFailed += OnEngineFailed;
    }

    public WorkspaceState Workspace { get; }
    public ObservableCollection<NavItem> NavItems { get; } = new ObservableCollection<NavItem>();

    public RelayCommand NavigateCommand { get; }
    public AsyncRelayCommand RetryCommand { get; }
    public RelayCommand DismissToastCommand { get; }

    public PageViewModel? CurrentPage
    {
        get => _currentPage;
        private set => SetProperty(ref _currentPage, value);
    }

    public string EngineState
    {
        get => _engineState;
        private set => SetProperty(ref _engineState, value);
    }

    public bool EngineReady
    {
        get => _engineReady;
        private set => SetProperty(ref _engineReady, value);
    }

    public UserFacingError? StartupError
    {
        get => _startupError;
        private set
        {
            if (SetProperty(ref _startupError, value))
            {
                OnPropertyChanged(nameof(HasStartupError));
            }
        }
    }

    public bool HasStartupError => _startupError != null;

    public ToastMessage? Toast
    {
        get => _toast;
        private set
        {
            if (SetProperty(ref _toast, value))
            {
                OnPropertyChanged(nameof(HasToast));
            }
        }
    }

    public bool HasToast => _toast != null;

    public async Task InitializeAsync()
    {
        StartupError = null;
        EngineReady = false;
        EngineState = Strings.EngineStarting;
        try
        {
            Workspace.Hello = await _api.HelloAsync();
            Workspace.Registry = await _api.GetCapabilitiesAsync();
            var profiles = await _api.GetProfilesAsync();
            Workspace.Profiles.Clear();
            foreach (var profile in profiles.Profiles)
            {
                Workspace.Profiles.Add(profile);
            }

            Workspace.ProfileId = profiles.Default;
            Workspace.Emulator = await _api.GetEmulatorStatusAsync();
            Workspace.Connection = await _api.GetConnectionStatusAsync();
            BuildNavigation(Workspace.Registry);
            EngineState = Strings.EngineReady + " · v" + Workspace.Hello.Version;
            EngineReady = true;
            Navigate("dashboard");
        }
        catch (Exception ex)
        {
            EngineState = Strings.EngineFailed;
            StartupError = ErrorPresenter.Present(ex);
        }
    }

    public void BuildNavigation(CapabilityRegistry registry)
    {
        NavItems.Clear();
        foreach (var pageId in PageOrder)
        {
            if (!_pages.TryGetValue(pageId, out var page))
            {
                continue;
            }

            if (IsPageAvailable(registry, pageId))
            {
                NavItems.Add(new NavItem(pageId, page.Title, page.Icon));
            }
        }
    }

    /// <summary>A page is offered when the audit confirmed a function for it that runs in WWDIAG today.</summary>
    public static bool IsPageAvailable(CapabilityRegistry registry, string pageId)
    {
        if (AlwaysVisible.Contains(pageId))
        {
            return true;
        }

        return registry.Capabilities.Any(c => c.UiPage == pageId && c.IsAvailable);
    }

    public void Navigate(string pageId)
    {
        if (!_pages.TryGetValue(pageId, out var page))
        {
            return;
        }

        foreach (var item in NavItems)
        {
            item.IsSelected = item.PageId == pageId;
        }

        CurrentPage = page;
        _ = ActivatePageAsync(page);
    }

    private async Task ActivatePageAsync(PageViewModel page)
    {
        try
        {
            await page.ActivateAsync();
        }
        catch (Exception ex)
        {
            ShowToast(ErrorPresenter.Present(ex).Title, true);
        }
    }

    public void ShowToast(string text, bool isError)
    {
        Toast = new ToastMessage(text, isError);
    }

    private void OnEngineEvent(object? sender, EngineEvent engineEvent)
    {
        if (engineEvent.Type == EventTypes.ConnectionChanged)
        {
            var info = engineEvent.As<ConnectionInfo>();
            _ui.Post(() => Workspace.Connection = info != null && info.Connected ? info : null);
        }
        else if (engineEvent.Type == EventTypes.EmulatorChanged)
        {
            var status = engineEvent.As<EmulatorStatus>();
            if (status != null)
            {
                _ui.Post(() => Workspace.Emulator = status);
            }
        }
    }

    private void OnEngineFailed(object? sender, EngineError error)
    {
        _ui.Post(() =>
        {
            EngineReady = false;
            EngineState = Strings.EngineFailed;
            StartupError = ErrorPresenter.FromEngine(error);
            Workspace.Connection = null;
        });
    }
}
