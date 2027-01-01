package com.zhixue.common.util;

import com.zhixue.common.api.ApiResponse;
import com.zhixue.common.api.ErrorCode;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Random;

import static org.junit.jupiter.api.Assertions.*;

class ExportPropertyTest {
    @Test
    void everyFormulaPrefixIsNeutralizedOnceEvenAfterSpacesAndCsvQuoting() throws Exception {
        // 45d67f4 / 3bcb768 / 0b31cf6。固定嵌入逗号，解开外层引号后核对完整单元格。
        var random = new Random(0x0b31cf6);
        for (String prefix : List.of("=", "+", "-", "@", "\t", "\r", "\n", "＝", "＋", "－", "＠", "文", "0", "'")) {
            for (int spaces = 0; spaces < 32; spaces++) {
                String value = " ".repeat(spaces) + prefix + random.nextInt() + ",甲\"乙\r\n丙";
                String expected = List.of("文", "0", "'").contains(prefix) ? value : "'" + value;
                List<String> row = List.of(value, "结束");
                byte[] csv = CsvWriter.write(List.of("列", "尾"), List.of(row));
                String text = new String(csv, StandardCharsets.UTF_8);
                String start = "\ufeff列,尾\r\n\"";
                String end = "\",结束\r\n";
                assertTrue(text.startsWith(start) && text.endsWith(end), text);
                String cell = text.substring(start.length(), text.length() - end.length());
                assertFalse(cell.replace("\"\"", "").contains("\""), cell);
                assertEquals(expected, cell.replace("\"\"", "\""), value);
                var stream = new ByteArrayOutputStream();
                CsvWriter.writeHeader(stream, List.of("列", "尾"));
                CsvWriter.writeRow(stream, row);
                assertArrayEquals(csv, stream.toByteArray());
            }
        }
    }

    @Test
    void everyNoPayloadEnvelopeSerializesAnObjectAndPreservesBusinessCode() {
        var mapper = new ObjectMapper();
        for (ErrorCode code : ErrorCode.values()) {
            var response = code == ErrorCode.SUCCESS ? ApiResponse.ok() : ApiResponse.fail(code, "提示" + code);
            var json = mapper.readTree(mapper.writeValueAsString(response));
            assertEquals("{}", json.get("data").toString(), code.name());
            assertEquals(code.getCode(), json.get("code").asInt());
            assertEquals(code == ErrorCode.SUCCESS, code.getCode() == 0);
        }
    }
}
