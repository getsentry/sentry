from sentry.notifications.models.pushdevice import PushDevice
from sentry.notifications.services.model import RpcPushDevice, RpcPushDeviceWithToken


def serialize_push_device(device: PushDevice) -> RpcPushDevice:
    return RpcPushDevice(
        id=device.id,
        user_id=device.user_id,
        platform=device.platform,
        bundle_id=device.bundle_id,
        environment=device.environment,
    )


def serialize_push_device_with_token(device: PushDevice) -> RpcPushDeviceWithToken:
    return RpcPushDeviceWithToken(**serialize_push_device(device).dict(), token=device.token)
