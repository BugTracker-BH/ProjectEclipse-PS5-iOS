// Strongly-typed reference assembly shim for UnityEngine.PS5Module (SDK 6.000 / Unity 2022.3.5f1)
// Used ONLY by VerifyManagedCompile.py when the proprietary PS5 PlaybackEngine DLL is not installed on disk.
namespace UnityEngine.PS5
{
    public static class PS5Input
    {
        public enum VibrationMode
        {
            Advanced = 1,
            Compatible = 2,
            Compatible2 = 3,
            AdvancedAndCompatible = 4,
            AdvancedAndCompatible2 = 5,
        }

        public enum GamepadTrigger
        {
            LeftTrigger = 0,
            RightTrigger = 1,
        }

        public struct GamepadTriggerEffectWeaponParam
        {
            public byte startPosition;
            public byte endPosition;
            public byte strength;
        }

        public struct GamepadTriggerEffectFeedbackParam
        {
            public byte position;
            public byte strength;
        }

        public struct GamepadTriggerEffectVibrationParam
        {
            public byte position;
            public byte amplitude;
            public byte frequency;
        }

        public static int PadSetVibrationMode(int slot, VibrationMode mode) => 0;
        public static int PadSetVibration(int slot, int largeMotor, int smallMotor) => 0;
        public static int SetGamepadTriggerEffectOff(int slot, GamepadTrigger trigger) => 0;
        public static int SetGamepadTriggerEffectWeapon(int slot, GamepadTrigger trigger, GamepadTriggerEffectWeaponParam param) => 0;
        public static int SetGamepadTriggerEffectFeedback(int slot, GamepadTrigger trigger, GamepadTriggerEffectFeedbackParam param) => 0;
        public static int SetGamepadTriggerEffectVibration(int slot, GamepadTrigger trigger, GamepadTriggerEffectVibrationParam param) => 0;
        public static bool PadIsConnected(int slot) => false;
    }

    public static class Utility
    {
        public enum VideoOutMode
        {
            STANDARD_59_94HZ = 0,
            HFR_119_88HZ = 1,
        }

        public struct VideoOutOutputStatus
        {
            public int refreshRate;
            public int resolutionWidth;
            public int resolutionHeight;
        }

        public static int videoOutPortHandle => 0;
        public static int GetVideoOutIsOutputSupported(int handle, VideoOutMode mode) => 0;
        public static int SetVideoOutMode(int handle, VideoOutMode mode) => 0;
        public static int GetVideoOutMode(out VideoOutMode mode)
        {
            mode = VideoOutMode.STANDARD_59_94HZ;
            return 0;
        }
        public static int GetVideoOutOutputStatus(int handle, out VideoOutOutputStatus status)
        {
            status = default;
            return 0;
        }
    }
}
