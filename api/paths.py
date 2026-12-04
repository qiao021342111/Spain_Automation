"""接口路径常量，与 YApi 项目 16 对齐。

业务封装只引用本文件，避免路径散落在各 api 类里。
"""

# ----- 西班牙订单 /spain/order -----
ORDER_CREATE = "/spain/order/createOrder"
ORDER_SAVE = "/spain/order/saveOrder"
ORDER_SAVE_APPLY = "/spain/order/saveApply"
ORDER_DELETE_APPLY = "/spain/order/deleteApply"
ORDER_DETAIL = "/spain/order/getOrderDetail"
ORDER_LIST = "/spain/order/listOrder"
ORDER_APPLY_DETAIL = "/spain/order/getApplyDetail"
ORDER_SET_POSITION = "/spain/order/setPosition"
ORDER_DOWNLOAD_FILE = "/spain/order/downloadFile"
ORDER_EXPORT_NAME_LIST = "/spain/order/exportNameList"
ORDER_BATCH_DOWNLOAD = "/spain/order/batchDownloadFile"
ORDER_COUNT_WAIT_PAY = "/spain/order/countWaitPayOrder"

# ----- 公共申请人：先拿 visaOrderApplyId，再 saveApply -----
APPLY_CREATE_INFO = "/visaOrderApply/createApplyInfo"

# ----- 大订单：删除参数名为 id（传签证订单号）-----
VISA_ORDER_DELETE = "/visaOrder/deleteOrder"

# ----- 西班牙预约提交 /spain/submit -----
SUBMIT_FIND_TIME_QUERYING = "/spain/submit/findHaveTimeQuerying"
SUBMIT = "/spain/submit/submit"
SUBMIT_QUERY_TIME = "/spain/submit/queryTime"
SUBMIT_APPOINTMENT = "/spain/submit/submitAppointment"
SUBMIT_CLOSE_HOSTED = "/spain/submit/closeHosted"
SUBMIT_CONFIRM_PAID = "/spain/submit/confirmPaid"
SUBMIT_LAST_SYNC_TASK = "/spain/submit/getLastSyncAppointmentTask"
SUBMIT_UPDATE_HOSTED_TIMES = "/spain/submit/updateHostedTimes"
