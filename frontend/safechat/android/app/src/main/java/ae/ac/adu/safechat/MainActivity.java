package ae.ac.adu.safechat;

import android.os.Bundle;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                // Go back inside the app first. On the chat list, send the app to the background.
                getBridge().getWebView().evaluateJavascript("window.safechatBack ? window.safechatBack() : false", (handled) -> {
                    if (!"true".equals(handled)) {
                        moveTaskToBack(true);
                    }
                });
            }
        });
    }
}
