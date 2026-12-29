#
# TWRP product makefile for OPPO PLT140 (OPPO A6x, MT6835)
#
$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/base.mk)
$(call inherit-product, device/oppo/PLT140/device.mk)

PRODUCT_DEVICE := PLT140
PRODUCT_NAME := twrp_PLT140
PRODUCT_BRAND := OPPO
PRODUCT_MODEL := PLT140
PRODUCT_MANUFACTURER := OPPO
PRODUCT_RELEASE_NAME := PLT140
