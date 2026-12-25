from functools import lru_cache

from .inspectable import IInspectable, IActivationFactory
from .types import *
from .winstring import HSTRING

combase = windll.LoadLibrary('combase.dll')
RoGetActivationFactory = combase.RoGetActivationFactory
RoGetActivationFactory.argtypes = (HSTRING, REFGUID, POINTER(IInspectable))
RoGetActivationFactory.restype = check_hresult


class RO_INIT_TYPE(INT):
    RO_INIT_SINGLETHREADED = 0
    RO_INIT_MULTITHREADED = 1


RoInitialize = combase.RoInitialize
RoInitialize.argtypes = (RO_INIT_TYPE,)
RoInitialize.restype = check_hresult

CoIncrementMTAUsage = combase.CoIncrementMTAUsage
CoIncrementMTAUsage.argtypes = (POINTER(c_void_p),)
CoIncrementMTAUsage.restype = check_hresult


@lru_cache()
def GetActivationFactory(classname, interface=IActivationFactory):
    insp = interface()
    RoGetActivationFactory(classname, interface.GUID, byref(insp))
    return insp


# GetActivationFactory 会缓存工厂, 后续在其它线程复用。进程里最后一个 COM 单元消失时
# (例如首次导入本模块的线程结束), COM 会卸载工厂背后的 DLL, 再通过缓存工厂调用就会读取
# 已解除映射的虚表而崩溃。只要进程还在运行, 就让多线程单元一直存活。
_mta_usage = c_void_p()
CoIncrementMTAUsage(byref(_mta_usage))
RoInitialize(RO_INIT_TYPE.RO_INIT_SINGLETHREADED)
