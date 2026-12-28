namespace WWDIAG.Application.Services;

/// <summary>User-visible texts that are not tied to one view. One place, ready for localisation.</summary>
public static class Strings
{
    public const string AppName = "WWDIAG";
    public const string Tagline = "Vehicle diagnostics platform";
    public const string SimulatorNotice =
        "Simulator data comes from the bundled ELM327 emulator's sample scenarios (a Toyota hybrid for 'car', a Yamaha UDS demo for 'mt05'). It is not data from a real vehicle and not VAG-specific.";
    public const string NoConnection = "Not connected";
    public const string EngineStarting = "Starting the diagnostic engine…";
    public const string EngineReady = "Engine ready";
    public const string EngineFailed = "Engine unavailable";

    public static readonly string[] VehicleStates =
    {
        "unknown", "ignition_on", "engine_idle", "engine_running", "cold_start", "warm_idle", "after_drive", "charging_ev", "custom",
    };
}
