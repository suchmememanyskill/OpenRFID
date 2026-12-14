from datetime import date

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from openrfid.core import (
    Appearance,
    Filament,
    Material,
    MetadataKey,
    ParseResult,
    ScanResult,
    Spool,
    TagAuthentication,
    TagType,
)
from openrfid.parsers import InvalidTagData
from openrfid.parsers.mifare_classic_tag_processor import MifareClassicTagProcessor

from . import constants as Constants


class CrealityTagProcessor(MifareClassicTagProcessor):
    format_name = "creality"

    def __init__(self, *, key: str | None = None, encryption_key: str | None = None):
        self.key = self.validated_hex_key(key, Constants.CREALITY_SALT_HASH)
        self.encryption_key = self.validated_hex_key(encryption_key, Constants.CREALITY_ENCRYPTION_KEY_HASH)

    def authenticate_tag(self, scan_result) -> TagAuthentication | None:
        if self.key is None:
            return None

        if scan_result.tag_type != TagType.MifareClassic1k:
            raise ValueError("CrealityTagProcessor can only authenticate Mifare Classic 1K tags")

        return self.__hkdf_create_key(scan_result.uid)
    
    def parse(self, scan_result: ScanResult, data: bytes) -> ParseResult | None:
        if scan_result.tag_type != TagType.MifareClassic1k:
            return None
        
        if len(data) < 112:
            return None
        data_subset = data[64:112]

        test1 = data_subset[3]
        test2 = data_subset[17]

        is_encrypted = not (test1 == 0x32 and test2 in [0x30, 0x23])

        if is_encrypted:
            if self.encryption_key is None:
                return None

            cipher = Cipher(
                algorithms.AES(self.encryption_key),
                modes.ECB(),
                backend=default_backend()
            )
            decryptor = cipher.decryptor()
            data_subset = decryptor.update(data_subset) + decryptor.finalize()

        if data_subset[3] != 0x32 or data_subset[17] not in (0x30, 0x23):
            return None
        try:
            data_str = data_subset[:34].decode("ascii")

            batch = data_str[0:3]
            year = 2000 + int(data_str[3:5])
            month = int(data_str[5], 16)
            day = int(data_str[6:8])
            supplier = data_str[8:12]
            material = data_str[12:17]
            color_prefix = data_str[17] # '0' or '#'
            color = (0xFF << 24) | int(data_str[18:24], 16)
            length_m = int(data_str[24:28])
            serial = data_str[28:34]
            reserve = data_subset[34:48]
        except ValueError as error:
            raise InvalidTagData("Invalid Creality fields") from error

        self.logger.debug("Found Creality filament tag:")
        self.logger.debug(" Batch: %s", batch)
        self.logger.debug(" Date: %04d-%02d-%02d", year, month, day)
        self.logger.debug(" Supplier: %s", supplier)
        self.logger.debug(" Material: %s", material)
        self.logger.debug(" Color: %s%X", color_prefix, color)
        self.logger.debug(" Length (m): %d", length_m)
        self.logger.debug(" Serial: %s", serial)
        self.logger.debug(" Reserve: %s", reserve)
        
        if material not in Constants.CREALITY_FILAMENT_CODE_TO_MATERIAL:
            raise InvalidTagData(f"Unknown Creality material code {material}")

        material_type, modifiers = Constants.CREALITY_FILAMENT_CODE_TO_MATERIAL[material]

        metadata = {
            MetadataKey.BRAND: "Creality",
            MetadataKey.SERIAL: serial,
            "material_code": material,
            "supplier_code": supplier,
        }
        try:
            metadata[MetadataKey.MANUFACTURING_DATE] = date(year, month, day).isoformat()
        except ValueError:
            self.logger.debug("Invalid manufacturing date on Creality tag")
        return self.result(
            scan_result,
            Filament(
                material=Material(material_type, modifiers),
                appearance=Appearance(colors_argb=(color,)),
                spool=Spool(filament_length_m=length_m or None),
                metadata=metadata,
            ),
        )
    
    def __hkdf_create_key(self, uid: bytes) -> TagAuthentication:
        if len(uid) != 4:
            raise ValueError("UID must be 4 bytes for CrealityTagProcessor")

        plaintext = uid + uid + uid + uid
        
        cipher = Cipher(
            algorithms.AES(self.key),
            modes.ECB(),
            backend=default_backend()
        )
        
        encryptor = cipher.encryptor()
        ciphertext = encryptor.update(plaintext) + encryptor.finalize()
        derived_key = ciphertext[:6]
        
        keys_a = [[0xFF] * 6 for _ in range(16)]  # Default keys
        keys_b = [[0xFF] * 6 for _ in range(16)]  # Default keys
        
        keys_a[1] = list(derived_key)
        
        return TagAuthentication(keys_a, keys_b)